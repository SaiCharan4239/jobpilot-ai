"""Scenarios 3 and 9: searches and emails that happen by themselves, at the user's local time."""

import base64
import hashlib
import hmac
import json
import re
import smtplib
import time
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from kombu.exceptions import OperationalError
from pydantic import SecretStr
from sqlalchemy import func, select, update

from app.connectors.http import FetchError
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.main import app
from app.models import (
    DiscoveryRun,
    EmailDelivery,
    EmailPreferences,
    EmailSchedule,
    EmailToken,
    Job,
    JobMatch,
    Notification,
    Schedule,
    ShortlistedJob,
    User,
)
from app.services.automation import schedules
from app.services.automation.times import next_occurrence
from app.services.email import providers, queue
from app.services.email.providers import EmailError, deliver
from app.worker import tasks
from app.worker.dispatch import dispatch
from tests.ats import ashby_job
from tests.test_discovery import BOARD, follow, let_time_pass
from tests.test_matching import PROFILE, save

ANA = "ana@example.com"
LONG_AGO = datetime(2026, 1, 1, tzinfo=UTC)
JOB = "<h2>Requirements</h2><ul><li>3+ years of experience with Python</li></ul>"


def rows(model, **where) -> list:
    with SessionLocal() as db:
        return list(db.scalars(select(model).filter_by(**where).order_by(model.created_at)))


def change(model, **values) -> None:
    with SessionLocal() as db:
        db.execute(update(model).values(**values))
        db.commit()


def make_due(model, email: str = ANA, at: datetime | None = None) -> None:
    """The configured moment has come."""
    at = at or datetime.now(UTC) - timedelta(seconds=1)
    with SessionLocal() as db:
        user_id = select(User.id).where(User.email == email).scalar_subquery()
        db.execute(update(model).where(model.user_id == user_id).values(next_run_at=at))
        db.commit()


def search_now(email: str = ANA) -> None:
    let_time_pass()
    make_due(Schedule, email)
    tasks.tick()


def mails(outbox, to: str = ANA) -> list:
    """Summaries and alerts, without the emails about the account."""
    return [m for m in outbox(to) if m["List-Unsubscribe"]]


def plain(message) -> str:
    return message.get_body(("plain",)).get_content()


def digest_now(outbox, email: str = ANA):
    before = len(mails(outbox, email))
    make_due(EmailSchedule, email)
    tasks.tick()
    sent = mails(outbox, email)
    assert len(sent) == before + 1
    return sent[-1]


@pytest.fixture
def searching(client, ats):
    """Ana follows a company with one job that she has seen before."""
    client.put("/api/automation/timezone", json={"timezone": "Asia/Kolkata"})
    save(client, **PROFILE)
    ats.ashby("northwind-pay", ashby_job("old", title="Office Manager"))
    follow(client, "Northwind Pay", BOARD)
    tasks.tick()  # plans everything that has no time yet
    return client


# --- When something is due ---


def test_times_are_local():
    noon = datetime(2026, 12, 28, 12, tzinfo=UTC)  # a Monday
    every_day = list(range(7))
    # 09:00 in Kolkata is 03:30 UTC, which has passed today.
    assert next_occurrence(["09:00"], every_day, "Asia/Kolkata", noon) == datetime(
        2026, 12, 29, 3, 30, tzinfo=UTC
    )
    assert next_occurrence(["09:00"], every_day, "America/New_York", noon) == datetime(
        2026, 12, 28, 14, tzinfo=UTC
    )
    assert next_occurrence(["09:00", "18:00"], every_day, "UTC", noon).hour == 18
    # Only Mondays, and this Monday's time has passed: a week later.
    assert next_occurrence(["09:00"], [0], "UTC", noon) == datetime(2027, 1, 4, 9, tzinfo=UTC)
    # Exactly now is not "after now", so nothing runs twice.
    assert next_occurrence(["12:00"], every_day, "UTC", noon).day == 29


def test_daylight_saving():
    every_day = list(range(7))
    berlin = "Europe/Berlin"
    before = datetime(2026, 3, 28, 12, tzinfo=UTC)
    # The local hour stays the same while the hour in UTC moves.
    assert next_occurrence(["09:00"], every_day, berlin, before).hour == 7
    assert next_occurrence(["09:00"], every_day, berlin, before - timedelta(days=1)).hour == 8
    # 02:30 does not exist on 29 March 2026, and exists twice on 25 October 2026.
    gap = next_occurrence(["02:30"], every_day, berlin, before)
    assert gap == datetime(2026, 3, 29, 1, 30, tzinfo=UTC)
    first = next_occurrence(["02:30"], every_day, berlin, datetime(2026, 10, 24, 12, tzinfo=UTC))
    assert first == datetime(2026, 10, 25, 0, 30, tzinfo=UTC)
    assert next_occurrence(["02:30"], every_day, berlin, first).day == 26


def test_new_accounts_get_a_daily_search_and_a_daily_email(client):
    out = client.get("/api/automation").json()
    assert out["timezone"] is None
    assert [(s["frequency"], s["times"], s["enabled"]) for s in out["schedules"]] == [
        ("daily", ["07:00"], True)
    ]
    body = {"timezone": "Asia/Kolkata", "detected": True}
    assert client.put("/api/automation/timezone", json=body).status_code == 204
    search = client.get("/api/automation").json()["schedules"][0]
    assert search["next_run_at"].endswith("T01:30:00Z")  # 07:00 in Kolkata
    overview = client.get("/api/email").json()
    assert overview["next_digest_at"].endswith("T03:30:00Z")
    assert overview["settings"]["digest_enabled"] is True
    # What the browser reports later does not replace it. A choice does.
    client.put("/api/automation/timezone", json={"timezone": "Asia/Tokyo", "detected": True})
    assert client.get("/api/automation").json()["timezone"] == "Asia/Kolkata"
    client.put("/api/automation/timezone", json={"timezone": "Asia/Tokyo"})
    assert client.get("/api/email").json()["next_digest_at"].endswith("T00:00:00Z")
    assert client.put("/api/automation/timezone", json={"timezone": "Mars/Base"}).status_code == 422


def test_schedules_can_be_created_changed_and_deleted(client, ats):
    base = {"frequency": "weekly", "times": ["18:15"], "weekdays": [4]}
    r = client.post("/api/automation/schedules", json=base)
    assert r.status_code == 201, r.text
    made = r.json()
    assert datetime.fromisoformat(made["next_run_at"]).weekday() == 4
    url = f"/api/automation/schedules/{made['id']}"
    r = client.put(url, json={**base, "frequency": "twice_daily", "times": ["20:00", "08:00"]})
    assert (r.json()["times"], r.json()["weekdays"]) == (["08:00", "20:00"], list(range(7)))
    for wrong in (
        {"times": ["25:00"]},
        {"weekdays": []},
        {"weekdays": [1, 2]},
        {"times": ["08:00", "09:00"]},
        {"frequency": "custom", "times": ["08:00", "08:20"]},  # too often
        {"min_score": 101},
        {"company_ids": ["00000000-0000-0000-0000-000000000000"]},
    ):
        assert client.put(url, json={**base, **wrong}).status_code == 422, wrong
    for _ in range(3):
        assert client.post("/api/automation/schedules", json=base).status_code == 201
    assert client.post("/api/automation/schedules", json=base).status_code == 409
    assert client.delete(url).status_code == 204
    assert client.delete(url).status_code == 404


# --- Scenario 3: automatic searches ---


def test_a_due_search_finds_new_jobs_and_tells_the_user(searching, ats, outbox):
    ats.ashby(
        "northwind-pay",
        ashby_job("old", title="Office Manager"),
        ashby_job("new", title="Senior Backend Engineer", descriptionHtml=JOB),
    )
    let_time_pass()
    tasks.tick()
    assert rows(DiscoveryRun) == []  # not due yet

    search_now()
    [run] = searching.get("/api/discovery-runs").json()
    assert (run["trigger"], run["status"], run["companies"][0]["new"]) == ("schedule", "done", 1)
    schedule = rows(Schedule)[0]
    assert schedule.last_run_at
    assert schedule.next_run_at > datetime.now(UTC)

    page = searching.get("/api/notifications").json()
    assert page["unread"] == 1
    assert page["items"][0]["title"].startswith(
        "New match: Senior Backend Engineer at Northwind Pay ("
    )
    [alert] = mails(outbox)
    assert alert["Subject"] == "New match: Senior Backend Engineer at Northwind Pay"
    assert "https://jobs.ashbyhq.com/northwind-pay/a-1/application" in plain(alert)

    # The same job is never announced again, by any number of searches.
    calls = len(ats.calls)
    tasks.tick()
    assert len(ats.calls) == calls
    search_now()
    assert len(rows(DiscoveryRun)) == 2
    assert len(mails(outbox)) == 1
    assert searching.get("/api/notifications").json()["total"] == 1


def test_a_missed_search_runs_once(searching):
    """After a week in which the server was off."""
    search_now()
    tasks.tick()
    assert len(rows(DiscoveryRun)) == 1


def test_paused_or_disabled_searches_do_not_run(searching, ats):
    calls = len(ats.calls)
    save(searching, preferences={**PROFILE["preferences"], "search_paused": True})
    search_now()
    assert (rows(DiscoveryRun), len(ats.calls)) == ([], calls)
    assert rows(Schedule)[0].next_run_at > datetime.now(UTC)
    save(searching, preferences=PROFILE["preferences"])
    item = searching.get("/api/automation").json()["schedules"][0]
    body = {k: v for k, v in item.items() if k not in ("id", "next_run_at", "last_run_at")}
    url = f"/api/automation/schedules/{item['id']}"
    searching.put(url, json={**body, "enabled": False})
    search_now()
    assert rows(DiscoveryRun) == []
    searching.put(url, json={**body, "enabled": True})
    search_now()
    assert len(rows(DiscoveryRun)) == 1


def test_a_schedule_can_be_narrowed(searching, ats, outbox):
    ats.ashby("fjord", ashby_job("f", title="Senior Backend Engineer", descriptionHtml=JOB))
    fjord = follow(searching, "Fjord", "https://jobs.ashbyhq.com/fjord")
    item = searching.get("/api/automation").json()["schedules"][0]
    url = f"/api/automation/schedules/{item['id']}"
    body = {"frequency": "daily", "times": ["07:00"], "company_ids": [fjord["id"]]}
    assert searching.put(url, json={**body, "target_countries": ["FR"]}).status_code == 200
    ats.ashby(
        "fjord",
        *(ashby_job(i, title="Senior Backend Engineer", descriptionHtml=JOB + i) for i in "fg"),
    )
    change(JobMatch, announced_at=None)
    ats.calls.clear()
    search_now()
    assert ats.calls == ["https://api.ashbyhq.com/posting-api/job-board/fjord"]
    assert mails(outbox) == []  # the jobs are in Berlin and London, not in France
    searching.put(url, json={**body, "target_roles": ["Backend Engineer"]})
    search_now()
    assert mails(outbox)[0]["Subject"] == "2 new jobs worth a look"
    # A schedule for a company that is gone does not turn into one for all companies.
    searching.delete(f"/api/companies/{fjord['id']}")
    assert rows(Schedule)[0].enabled is False


def test_failed_companies_are_tried_again_later(searching, ats):
    board = "https://api.ashbyhq.com/posting-api/job-board/northwind-pay"
    works = ats.answers[board]
    ats.ashby("fjord", ashby_job("f"))
    follow(searching, "Fjord", "https://jobs.ashbyhq.com/fjord")
    ats.answers[board] = FetchError("The job board did not answer.")
    search_now()
    [run] = rows(DiscoveryRun)
    assert (run.status, run.attempt) == ("done", 1)
    assert run.retry_at > datetime.now(UTC) + timedelta(minutes=30)
    tasks.tick()
    assert rows(DiscoveryRun)[0].attempt == 1

    ats.calls.clear()
    for attempt in (2, 3):
        let_time_pass()
        change(DiscoveryRun, retry_at=LONG_AGO)
        tasks.tick()
        assert rows(DiscoveryRun)[0].attempt == attempt
    assert ats.calls == [board, board]  # the company that worked was not asked again
    assert rows(DiscoveryRun)[0].retry_at is None
    [note] = searching.get("/api/notifications").json()["items"]
    assert (note["title"], note["body"]) == (
        "Some companies could not be checked",
        "Northwind Pay",
    )
    ats.answers[board] = works
    search_now()
    assert rows(DiscoveryRun)[1].retry_at is None


def test_a_search_that_was_cut_off_is_finished_later(searching):
    make_due(Schedule)
    [run_id] = schedules.claim_due(datetime.now(UTC))
    make_due(Schedule, at=LONG_AGO)
    tasks.tick()  # a run that is going on is not doubled, and the schedule waits for it
    assert len(rows(DiscoveryRun)) == 1
    assert rows(Schedule)[0].next_run_at == LONG_AGO
    change(DiscoveryRun, attempt_started_at=datetime.now(UTC) - timedelta(hours=1))
    change(Schedule, next_run_at=datetime.now(UTC) + timedelta(hours=1))
    tasks.tick()
    [run] = rows(DiscoveryRun)
    assert (run.id, run.status, run.attempt) == (run_id, "done", 2)


def test_work_is_done_without_a_queue(client, monkeypatch):
    done = []
    monkeypatch.setattr(tasks.score_jobs, "run", done.append)

    def down(**_):
        raise OperationalError("no broker")

    monkeypatch.setattr(tasks.score_jobs, "apply_async", down)
    dispatch(tasks.score_jobs, "me")
    assert done == ["me"]


# --- Scenario 9: the daily email ---


def test_digest_with_and_without_new_jobs(searching, ats, outbox):
    ats.ashby(
        "northwind-pay",
        ashby_job("old", title="Office Manager"),
        ashby_job("new", title="Senior <Backend> Engineer & more", descriptionHtml=JOB),
    )
    item = searching.get("/api/email").json()["settings"]
    searching.put("/api/email/settings", json={**item, "alert_matches": False})
    make_due(EmailSchedule)
    search_now()
    [message] = mails(outbox)  # the search ran first, so its job is in the summary
    assert message["Subject"].startswith("1 new matching job")
    text, html = plain(message), message.get_body(("html",)).get_content()
    assert "Your JobPilot search is running successfully." in text
    assert "Senior <Backend> Engineer & more, Northwind Pay" in text
    assert "Senior &lt;Backend&gt; Engineer &amp; more" in html
    assert "<Backend>" not in html
    job_id = next(j.id for j in rows(Job) if "Backend" in j.title)
    for link in (f"http://testserver/jobs/{job_id}", "http://testserver/emails", "/unsubscribe?"):
        assert link in text and link in html
    assert "(Asia/Kolkata)" in text
    assert "Upload a resume: http://testserver/resumes" in text

    overview = searching.get("/api/email").json()
    assert overview["last_digest_at"] and overview["next_digest_at"].endswith("T03:30:00Z")
    assert [(d["kind"], d["status"]) for d in overview["deliveries"]] == [("digest", "sent")]

    # Nothing new since then: an email all the same, that does not repeat the old job as new.
    search_now()
    message = digest_now(outbox)
    assert message["Subject"] == "No new matching jobs today"
    assert (
        "Your JobPilot search is running successfully. No new matching jobs were discovered "
        "today. We are continuing to monitor your target companies." in plain(message)
    )
    assert "Backend" not in plain(message)
    tasks.tick()
    assert len(mails(outbox)) == 2


def test_digest_says_when_the_search_is_not_running(client, ats, outbox):
    tasks.tick()
    assert "has no companies to check yet" in plain(digest_now(outbox))
    ats.ashby("northwind-pay", ashby_job("1"))
    follow(client, "Northwind Pay", BOARD)
    assert "No search was completed since your last summary" in plain(digest_now(outbox))
    ats.answers.clear()
    search_now()
    text = plain(digest_now(outbox))
    assert "The last check of Northwind Pay did not work" in text
    assert "successfully" not in text
    change(Schedule, enabled=False)
    assert "No automatic search is switched on" in plain(digest_now(outbox))
    save(client, preferences={"search_paused": True})
    assert "is paused" in plain(digest_now(outbox))


def test_digest_reports_closed_jobs_and_waiting_resumes(searching, ats, outbox):
    ats.ashby(
        "northwind-pay",
        ashby_job("a", title="Senior Backend Engineer"),
        ashby_job("b", title="Backend Engineer"),
        ashby_job("c", title="Cook"),
    )
    search_now()
    digest_now(outbox)
    for job in rows(Job):
        if job.title != "Office Manager":
            searching.put(f"/api/jobs/{job.id}/shortlist")
    ats.ashby("northwind-pay", ashby_job("b", title="Backend Engineer"))
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(ShortlistedJob)) == 3
    search_now()
    text = plain(digest_now(outbox))
    assert "Senior Backend Engineer, Northwind Pay (on your shortlist)" in text
    assert "* Backend Engineer, Northwind Pay: choose which resume to use" in text
    assert "Office Manager" not in text


def test_email_settings_are_followed(searching, ats, outbox):
    ats.ashby(
        "northwind-pay",
        ashby_job(
            "new", title="Backend Engineer", descriptionHtml=JOB.replace("Python", "Haskell")
        ),
    )
    base = searching.get("/api/email").json()["settings"]

    def put(**values):
        r = searching.put("/api/email/settings", json={**base, **values})
        assert r.status_code == 204, r.text

    put(paused=True)
    make_due(EmailSchedule)
    search_now()
    assert mails(outbox) == [] and rows(EmailDelivery) == []
    put(digest_enabled=False)
    make_due(EmailSchedule)
    tasks.tick()
    assert mails(outbox) == []
    assert searching.get("/api/email").json()["next_digest_at"] is None
    put(min_score=100, include_profile=False, frequency="weekly", weekdays=[2], time="18:30")
    text = plain(digest_now(outbox))
    assert "No new matching jobs since your last summary" in text
    assert "MISSING" not in text
    following = rows(EmailSchedule)[0].next_run_at
    assert (following.weekday(), following.hour) == (2, 13)
    put(paused=False)
    r = searching.put("/api/email/settings", json={**base, "frequency": "weekly", "weekdays": []})
    assert r.status_code == 422


def test_send_now_does_not_use_up_the_jobs(searching, ats, outbox):
    ats.ashby("northwind-pay", ashby_job("n", title="Senior Backend Engineer", descriptionHtml=JOB))
    search_now()
    before = len(mails(outbox))
    assert searching.post("/api/email/send-now").status_code == 202
    assert len(mails(outbox)) == before + 1
    assert "Senior Backend Engineer" in plain(digest_now(outbox))


def test_waiting_resume_is_mentioned_once(searching, outbox):
    job_id = rows(Job)[0].id
    searching.put(f"/api/jobs/{job_id}/shortlist")
    now = datetime.now(UTC)
    change(ShortlistedJob, status="review", requested_at=now - timedelta(minutes=12))
    tasks.tick()
    assert mails(outbox) == []  # the user may still be looking at it
    change(ShortlistedJob, updated_at=now - timedelta(minutes=11))
    for _ in range(2):
        tasks.tick()
    [message] = mails(outbox)
    assert message["Subject"] == "Resume ready for your approval: Office Manager"
    assert f"/jobs/{job_id}/resume" in plain(message)


# --- Sending ---


def fail_with(monkeypatch, error: Exception) -> list:
    tried = []

    def send(_msg, key):
        tried.append(key)
        raise error

    monkeypatch.setitem(providers.PROVIDERS, "file", send)
    return tried


def test_failed_emails_are_retried_and_lose_nothing(searching, ats, outbox, monkeypatch):
    ats.ashby("northwind-pay", ashby_job("n", title="Senior Backend Engineer", descriptionHtml=JOB))
    change(EmailPreferences, alert_matches=False)
    search_now()
    works = providers.PROVIDERS["file"]
    tried = fail_with(monkeypatch, EmailError("The mail server could not be reached."))
    make_due(EmailSchedule)
    tasks.tick()
    [row] = rows(EmailDelivery)
    assert (row.status, row.attempts) == ("queued", 1)
    tasks.tick()
    assert len(tried) == 1  # waits for a minute first
    for _ in range(4):
        change(EmailDelivery, next_attempt_at=LONG_AGO)
        tasks.tick()
    [row] = rows(EmailDelivery)
    assert (row.status, row.attempts, len(tried)) == ("failed", 5, 5)
    assert len(set(tried)) == 1  # one key, so a provider can tell that it is the same email
    assert searching.get("/api/email").json()["failed_last_30_days"] == 1
    assert "could not be sent" in searching.get("/api/notifications").json()["items"][0]["title"]
    # The next summary still contains the job.
    monkeypatch.setitem(providers.PROVIDERS, "file", works)
    assert "Senior Backend Engineer" in plain(digest_now(outbox))


def test_an_email_is_sent_once(searching, outbox, monkeypatch):
    make_due(EmailSchedule, at=LONG_AGO)
    queue.queue_due_digests(datetime.now(UTC))
    make_due(EmailSchedule, at=LONG_AGO)  # the same planned time again, as after a crash
    queue.queue_due_digests(datetime.now(UTC))
    assert len(rows(EmailDelivery)) == 1
    change(EmailDelivery, status="queued")
    [row] = rows(EmailDelivery)
    queue.send(row.id)
    queue.send(row.id)
    assert len(mails(outbox)) == 1
    fail_with(monkeypatch, EmailError("Refused.", permanent=True))
    searching.post("/api/email/send-now")
    assert rows(EmailDelivery)[-1].status == "failed"


def test_an_old_email_is_not_sent(searching, outbox):
    make_due(EmailSchedule)
    queue.queue_due_digests(datetime.now(UTC))
    change(EmailDelivery, expires_at=LONG_AGO)
    tasks.tick()
    assert (rows(EmailDelivery)[0].status, mails(outbox)) == ("failed", [])


def test_unsubscribe(client, outbox):
    tasks.tick()
    message = digest_now(outbox)
    assert message["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    url = message["List-Unsubscribe"].strip("<>").replace("\n", "").replace(" ", "")
    anonymous = TestClient(app)
    r = anonymous.post(
        url, content="List-Unsubscribe=One-Click", headers={"Content-Type": "text/plain"}
    )
    assert r.status_code == 204, r.text
    settings = client.get("/api/email").json()["settings"]
    assert (settings["digest_enabled"], settings["alert_matches"]) == (False, True)

    token = re.search(r"/unsubscribe\?token=(\S+)", plain(message)).group(1)
    path = "/api/email/unsubscribe"
    assert anonymous.post(path, json={"token": token, "stop": "alerts"}).status_code == 204
    assert client.get("/api/email").json()["settings"]["alert_matches"] is False
    assert anonymous.post(path, json={"token": token, "stop": "all"}).status_code == 204
    assert client.get("/api/email").json()["settings"]["paused"] is True
    assert anonymous.post(path, json={"token": "x" * 40, "stop": "all"}).status_code == 400
    # The link opens nothing else.
    assert anonymous.get("/api/email", params={"token": token}).status_code == 401


SECRET = base64.b64encode(b"a-secret-for-tests").decode()


def report(kind: str, delivery_id, secret: str = SECRET, age: int = 0, **data) -> int:
    body = json.dumps(
        {
            "type": kind,
            "data": {"email_id": "re_1", "tags": {"delivery": str(delivery_id)}, **data},
        }
    )
    stamp = str(int(time.time()) - age)
    mac = hmac.new(base64.b64decode(secret), f"m1.{stamp}.{body}".encode(), hashlib.sha256)
    headers = {
        "svix-id": "m1",
        "svix-timestamp": stamp,
        "svix-signature": "v1,wrong v1," + base64.b64encode(mac.digest()).decode(),
    }
    return (
        TestClient(app)
        .post("/api/email/webhooks/resend", content=body, headers=headers)
        .status_code
    )


def test_delivery_reports(client, outbox, monkeypatch):
    client.post("/api/email/send-now")
    row_id = rows(EmailDelivery)[0].id
    assert report("email.delivered", row_id) == 404  # not configured
    monkeypatch.setattr(get_settings(), "resend_webhook_secret", SecretStr("whsec_" + SECRET))
    assert report("email.delivered", row_id, secret=base64.b64encode(b"no").decode()) == 401
    assert report("email.delivered", row_id, age=3600) == 401
    assert rows(EmailDelivery)[0].status == "sent"
    assert report("email.opened", row_id) == 204
    assert report("email.delivered", row_id) == 204
    assert rows(EmailDelivery)[0].status == "delivered"
    assert report("email.bounced", row_id, bounce={"type": "Permanent"}) == 204
    overview = client.get("/api/email").json()
    assert overview["deliveries"][0]["status"] == "bounced"
    assert overview["undeliverable_at"]
    # Nothing more goes to that address until the user says that it works.
    before = len(mails(outbox))
    make_due(EmailSchedule)
    tasks.tick()
    assert client.post("/api/email/send-now").status_code == 409
    assert len(mails(outbox)) == before
    assert client.post("/api/email/confirm-address").status_code == 204
    assert client.post("/api/email/send-now").status_code == 202
    assert report("email.complained", rows(EmailDelivery)[-1].id) == 204
    assert client.get("/api/email").json()["settings"]["paused"] is True


def test_providers(monkeypatch):
    s = get_settings()
    calls = []

    def post(url, headers, json, timeout):
        calls.append((url, headers, json))
        return httpx.Response(status, json={"id": "re_1"}, headers={"X-Message-Id": "sg_1"})

    monkeypatch.setattr("app.services.email.providers.httpx.post", post)
    monkeypatch.setattr(s, "resend_api_key", SecretStr("rk"))
    monkeypatch.setattr(s, "sendgrid_api_key", SecretStr("sk"))
    args = (ANA, "Hello", "text", "<p>html</p>", {"List-Unsubscribe": "<http://x>"}, "key-1")
    status = 200
    monkeypatch.setattr(s, "email_provider", "resend")
    assert deliver(*args) == providers.Sent("resend", "re_1")
    url, headers, body = calls[-1]
    assert (headers["Idempotency-Key"], body["to"], body["html"].strip()) == (
        "key-1",
        [ANA],
        "<p>html</p>",
    )
    assert body["headers"]["List-Unsubscribe"] == "<http://x>"
    monkeypatch.setattr(s, "email_provider", "sendgrid")
    assert deliver(*args) == providers.Sent("sendgrid", "sg_1")
    assert calls[-1][2]["personalizations"] == [{"to": [{"email": ANA}]}]

    for status, permanent, unclear in (  # noqa: B007  read by `post`
        (422, True, False),
        (429, False, False),
        (503, False, True),
    ):
        with pytest.raises(EmailError) as caught:
            deliver(*args)
        assert (caught.value.permanent, caught.value.unclear) == (permanent, unclear)

    # The fallback is used only when the email certainly did not go out.
    monkeypatch.setattr(s, "email_smtp_fallback", True)
    monkeypatch.setattr(providers, "_send_smtp", lambda msg, key: None)
    with pytest.raises(EmailError):
        deliver(*args)
    status = 401
    assert deliver(*args).provider == "smtp"

    sent = []
    fake = SimpleNamespace(send_email=lambda **kw: sent.append(kw) or {"MessageId": "ses_1"})
    monkeypatch.setattr("app.services.email.providers.boto3.client", lambda *_, **__: fake)
    monkeypatch.setattr(s, "email_provider", "ses")
    assert deliver(*args) == providers.Sent("ses", "ses_1")
    assert b"List-Unsubscribe" in sent[0]["Content"]["Raw"]["Data"]


def test_smtp_errors(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "smtp_host", "mail.test")
    monkeypatch.setattr(s, "smtp_starttls", False)

    class Server:
        error: Exception | None = None

        def __init__(self, *_, **__):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def send_message(self, _):
            if self.error:
                raise self.error

    monkeypatch.setattr("app.services.email.providers.smtplib.SMTP", Server)
    msg = EmailMessage()
    providers._send_smtp(msg, None)
    for error, permanent, unclear in (
        (smtplib.SMTPRecipientsRefused({ANA: (550, b"no such user")}), True, False),
        (smtplib.SMTPRecipientsRefused({ANA: (451, b"later")}), False, False),
        (smtplib.SMTPDataError(554, b"no"), True, False),
        (smtplib.SMTPServerDisconnected("gone"), False, True),
    ):
        Server.error = error
        with pytest.raises(EmailError) as caught:
            providers._send_smtp(msg, None)
        assert (caught.value.permanent, caught.value.unclear) == (permanent, unclear), error


# --- Notifications, isolation, upkeep ---


def test_notifications_can_be_read(searching, ats):
    ats.ashby(
        "northwind-pay",
        *(
            ashby_job(i, title="Senior Backend Engineer", descriptionHtml=JOB + i)
            for i in ("x", "y")
        ),
    )
    search_now()
    [note] = searching.get("/api/notifications").json()["items"]
    assert note["title"] == "2 new matching jobs"
    assert note["link"] == "/jobs?preferred=true&min_score=70"
    assert searching.post("/api/notifications/read", json={"ids": [note["id"]]}).status_code == 204
    assert searching.get("/api/notifications").json()["unread"] == 0
    assert searching.get("/api/notifications", params={"unread_only": True}).json()["items"] == []


def test_users_have_their_own_automation(new_user, searching, ats, outbox):
    """Scenario 10: schedules, emails and notifications of one user never reach another."""
    ben = new_user("ben@example.com")
    tasks.tick()
    ats.ashby("northwind-pay", ashby_job("n", title="Senior Backend Engineer", descriptionHtml=JOB))
    search_now()
    digest_now(outbox)
    assert len(mails(outbox)) == 2
    assert mails(outbox, "ben@example.com") == []
    assert ben.get("/api/notifications").json()["total"] == 0
    assert ben.get("/api/email").json()["deliveries"] == []
    assert ben.get("/api/discovery-runs").json() == []

    schedule = searching.get("/api/automation").json()["schedules"][0]
    url = f"/api/automation/schedules/{schedule['id']}"
    body = {"frequency": "daily", "times": ["01:00"]}
    company = searching.get("/api/companies").json()[0]["id"]
    assert ben.put(url, json=body).status_code == 404
    assert ben.delete(url).status_code == 404
    r = ben.post("/api/automation/schedules", json={**body, "company_ids": [company]})
    assert r.status_code == 422
    note = searching.get("/api/notifications").json()["items"][0]["id"]
    ben.post("/api/notifications/read", json={"ids": [note]})
    ben.post("/api/notifications/read", json={})
    assert searching.get("/api/notifications").json()["unread"] == 1
    assert searching.get("/api/automation").json()["schedules"] == [schedule]
    text = plain(digest_now(outbox, "ben@example.com"))
    assert "Northwind" not in text


def test_unverified_addresses_get_nothing(client, outbox):
    TestClient(app).post(
        "/api/auth/register", json={"email": "new@example.com", "password": "correct horse"}
    )
    change(EmailSchedule, next_run_at=LONG_AGO)
    tasks.tick()
    assert mails(outbox, "new@example.com") == []


def test_worker_status_and_clean_up(client):
    assert client.get("/api/automation").json()["worker_running"] is False
    tasks.tick()
    assert client.get("/api/automation").json()["worker_running"] is True
    client.post("/api/email/send-now")
    client.post("/api/auth/forgot-password", json={"email": ANA})
    change(EmailDelivery, created_at=datetime.now(UTC) - timedelta(days=8))
    change(EmailToken, expires_at=LONG_AGO)
    tasks.clean_up()
    [row] = rows(EmailDelivery)
    assert row.content is None and row.subject
    assert rows(EmailToken) == []
    assert client.get("/api/auth/me").status_code == 200
    change(EmailDelivery, created_at=LONG_AGO)
    tasks.clean_up()
    assert rows(EmailDelivery) == [] and rows(Notification) == []
