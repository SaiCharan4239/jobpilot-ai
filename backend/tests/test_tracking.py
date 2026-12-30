"""Keeping track of applications: one list, stages with their history, interviews, reminders."""

import io
import json
import zipfile
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select, text, update

from app.core.db import SessionLocal
from app.models import (
    Application,
    ApplicationEvent,
    EmailDelivery,
    ResumeVersion,
    ShortlistedJob,
    User,
)
from app.services.applying import automatic, reminders
from app.worker import tasks
from tests.test_applying import add_job, ana, apply, queue_only, settings  # noqa: F401

TODAY = datetime.now(UTC).date()
EMAIL = "ana@example.com"


def add(client, **changes) -> dict:
    body = {"title": "Data Engineer", "company": "Fabrikam", "applied_on": str(TODAY)} | changes
    r = client.post("/api/applications", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def stage(client, app: dict, name: str, **more) -> dict:
    r = client.post(f"/api/applications/{app['id']}/stage", json={"stage": name} | more)
    assert r.status_code == 200, r.text
    return r.json()


def meet(client, app: dict, at: datetime, kind: str = "video", **more) -> dict:
    body = {"kind": kind, "starts_at": at.isoformat()} | more
    r = client.post(f"/api/applications/{app['id']}/interviews", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def listed(client, **params) -> dict:
    r = client.get("/api/applications", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def kinds(app: dict) -> list[str]:
    return [e["kind"] for e in reversed(app["history"])]


def test_an_application_added_by_hand(client):
    day = TODAY - timedelta(days=9)
    app = add(client, applied_on=str(day), stage="interview", reference="F-1", location="Pune",
              countries=["IN"], notes="Referred by Sam", url="https://example.com/job")  # fmt: skip
    assert (app["status"], app["stage"], app["manual"]) == ("submitted", "interview", True)
    assert app["submitted_at"][:10] == str(day) and app["confirmed_by"] == "user"
    assert app["confirmation"]["reference"] == "F-1" and app["notes"] == "Referred by Sam"
    assert app["locations"] == ["Pune"] and app["url"] == "https://example.com/job"
    assert kinds(app) == ["applied", "interview"]
    # Notes and such are not readable in the database.
    with SessionLocal() as db:
        raw = db.execute(text("SELECT notes, snapshot FROM applications")).one()
        assert b"Sam" not in bytes(raw[0]) and b"Pune" not in bytes(raw[1])

    url = f"/api/applications/{app['id']}"
    changed = client.patch(url, json={"notes": None, "reference": "F-2"}).json()
    assert changed["notes"] is None and changed["confirmation"]["reference"] == "F-2"
    later = {"applied_on": str(TODAY + timedelta(days=3)), "title": "x", "company": "y"}
    assert client.post("/api/applications", json=later).json()["detail"]["code"] == "in_future"
    bad = {"applied_on": str(TODAY), "title": "x", "company": "y", "url": "javascript:alert(1)"}
    assert client.post("/api/applications", json=bad).status_code == 422
    assert client.delete(url).status_code == 204 and client.get(url).status_code == 404
    with SessionLocal() as db:
        assert db.scalars(select(ApplicationEvent)).all() == []


def test_stages_and_their_history(client):
    app = add(client)
    app = stage(client, app, "assessment", note="Coding task", happened_on=str(TODAY))
    app = stage(client, app, "assessment")  # nothing changed
    app = stage(client, app, "offer")
    app = stage(client, app, "interview", note="Entered the wrong one")  # can be corrected
    assert app["stage"] == "interview" and app["status"] == "submitted"
    assert kinds(app) == ["applied", "assessment", "offer", "interview"]
    assert app["history"][2]["note"] == "Coding task" and app["history"][2]["by"] == "user"
    soon = str(TODAY + timedelta(days=2))
    url = f"/api/applications/{app['id']}"
    assert client.patch(url, json={"follow_up_on": soon}).json()["follow_up_on"] == soon
    assert stage(client, app, "rejected")["follow_up_on"] is None  # nothing to follow up on
    assert client.post(f"{url}/stage", json={"stage": "hired"}).status_code == 422


def test_what_the_agent_works_on_has_a_history_but_no_stage(ana, monkeypatch):  # noqa: F811
    queue_only(monkeypatch)
    app = apply(ana, add_job())
    assert app["stage"] is None and kinds(app) == ["queued"] and app["history"][0]["by"] == "user"
    url = f"/api/applications/{app['id']}"
    assert ana.post(f"{url}/stage", json={"stage": "offer"}).json()["detail"]["code"] == "not_sent"
    body = {"kind": "video", "starts_at": datetime.now(UTC).isoformat()}
    assert ana.post(f"{url}/interviews", json=body).status_code == 409
    assert ana.delete(url).json()["detail"]["code"] == "not_manual"
    app = ana.post(f"{url}/cancel").json()
    assert kinds(app) == ["queued", "cancelled"] and app["stage"] is None


def test_applied_without_jobpilot(ana, monkeypatch):  # noqa: F811
    queue_only(monkeypatch)
    job = add_job()
    day = TODAY - timedelta(days=1)
    url = f"/api/jobs/{job}/application/applied"
    app = ana.post(url, json={"applied_on": str(day)}).json()
    assert (app["stage"], app["manual"]) == ("applied", True)
    assert app["submitted_at"][:10] == str(day)
    assert ana.post(url, json={"applied_on": str(day)}).status_code == 409
    assert apply(ana, job)["status"] == "submitted"  # asking the agent does nothing
    # An application that the agent did not finish becomes a sent one.
    other = add_job("http://127.0.0.1:1/other", title="Platform Engineer")
    first = apply(ana, other)
    ana.post(f"/api/applications/{first['id']}/cancel")
    app = ana.post(f"/api/jobs/{other}/application/applied", json={"applied_on": str(day)}).json()
    assert app["id"] == first["id"] and app["stage"] == "applied" and not app["manual"]
    assert app["submitted_at"][:10] == str(day)


def test_never_applies_again_for_what_the_user_entered(ana, monkeypatch):  # noqa: F811
    add(ana, title="backend engineer", company="northwind pay")
    job = add_job(title="Backend Engineer")
    app = apply(ana, job)
    assert app["status"] != "submitted" and "already" in app["message"].lower()
    with SessionLocal() as db:
        db.execute(text("DELETE FROM applications WHERE trigger = 'user'"))
        db.commit()
        user_id = db.scalars(select(User.id)).one()
    queue_only(monkeypatch)
    settings(ana, automatic=True, min_score=50)
    assert automatic.apply_for(user_id) == 0


def test_the_list(ana, monkeypatch):  # noqa: F811
    queue_only(monkeypatch)
    jobs = [add_job(f"http://127.0.0.1:1/{i}", title=f"Engineer {i}") for i in range(4)]
    with SessionLocal() as db:
        user_id = db.scalars(select(User.id)).one()
        for job, status in zip(jobs, ("choose", "review", "approved", "approved"), strict=True):
            row = ShortlistedJob(user_id=user_id, job_id=job, status=status)
            if status == "approved":
                row.resume_version_id = db.scalars(select(ResumeVersion.id)).first()
                row.approved_at = datetime.now(UTC)
            db.add(row)
        db.commit()
    apply(ana, jobs[3])  # has an application now, so it is listed once
    add(ana, title="Analyst 100%", company="Zeta", countries=["IN", "DE"], stage="rejected",
        applied_on=str(TODAY - timedelta(days=3)))  # fmt: skip
    b = add(ana, title="Analyst", company="Alpha")
    meet(ana, b, datetime.now(UTC) + timedelta(days=2))

    page = listed(ana)
    assert page["counts"] == {"shortlisted": 1, "resume_pending": 1, "resume_approved": 1,
                              "in_progress": 1, "rejected": 1, "interview": 1}  # fmt: skip
    assert page["total"] == 6 and page["countries"] == ["DE", "IN"]
    assert page["items"][0]["title"] == "Analyst" and page["items"][0]["next_interview_at"]
    assert page["items"][-1]["state"] == "rejected"
    names = lambda **p: [a["title"] for a in listed(ana, **p)["items"]]  # noqa: E731
    assert names(q="zeta anal") == ["Analyst 100%"] and names(q="0%") == ["Analyst 100%"]
    assert names(state=["interview", "rejected"], sort="company") == ["Analyst", "Analyst 100%"]
    assert names(sort="applied")[:2] == ["Analyst", "Analyst 100%"]
    assert names(country="IN") == ["Analyst 100%"]
    assert names(sort="title", page=2, page_size=4) == ["Engineer 2", "Engineer 3"]
    # What a filter would show stays visible while another is chosen.
    assert listed(ana, state="interview")["counts"] == page["counts"]
    assert ana.get("/api/applications", params={"state": "x"}).status_code == 422


def test_interviews(client):
    app = add(client)
    at = datetime.now(UTC) + timedelta(days=3)
    app = meet(client, app, at, "assessment", minutes=90)
    assert app["stage"] == "assessment"
    app = meet(client, app, at + timedelta(days=1), place="https://meet.example.com/x", people="Jo")
    assert app["stage"] == "interview"
    assert kinds(app) == [
        "applied", "interview_added", "assessment", "interview_added", "interview",
    ]  # fmt: skip
    second = app["interviews"][1]
    assert (second["place"], second["people"]) == ("https://meet.example.com/x", "Jo")
    assert [u["kind"] for u in client.get("/api/applications/upcoming").json()] == [
        "assessment", "video",
    ]  # fmt: skip
    url = f"/api/interviews/{second['id']}"
    moved = {"kind": "onsite", "starts_at": (at + timedelta(days=2)).isoformat()}
    app = client.put(url, json=moved).json()
    assert app["interviews"][1]["kind"] == "onsite" and kinds(app)[-1] == "interview_moved"
    app = client.delete(url).json()
    assert len(app["interviews"]) == 1 and kinds(app)[-1] == "interview_removed"
    assert app["stage"] == "interview"  # the user knows better
    stage(client, app, "withdrawn")
    assert client.get("/api/applications/upcoming").json() == []
    naive = {"kind": "video", "starts_at": "2030-01-01T10:00:00"}
    r = client.post(f"/api/applications/{app['id']}/interviews", json=naive)
    assert r.status_code == 422


def titles(client) -> list[str]:
    params = {"unread_only": True}
    items = client.get("/api/notifications", params=params).json()["items"]
    return [n["title"] for n in items]


def test_interview_reminders_come_once(client, outbox):
    assert (
        client.put("/api/automation/timezone", json={"timezone": "Asia/Kolkata"}).status_code == 204
    )
    app = add(client)
    now = datetime.now(UTC)
    at = now + timedelta(days=2)
    row = meet(client, app, at, place="Room 5")["interviews"][0]
    before = len(outbox(EMAIL))

    def after(moment: datetime) -> list[str]:
        reminders.remind(moment)
        reminders.remind(moment + timedelta(minutes=1))
        with SessionLocal() as db:  # these were queued for a moment that is still to come
            waiting = update(EmailDelivery).where(EmailDelivery.status == "queued")
            db.execute(waiting.values(next_attempt_at=now))
            db.commit()
        tasks._send_due()
        return [m["Subject"] for m in outbox(EMAIL)[before:]]

    assert after(now) == []
    day = "Video interview coming up: Data Engineer at Fabrikam"
    assert after(at - timedelta(hours=23)) == [day] and titles(client) == [day]
    mail = outbox(EMAIL)[-1].get_body(("plain",)).get_content()
    assert "IST" in mail and "Room 5" in mail and f"/applications/{app['id']}" in mail
    # Moved to another day: the old reminder is gone, and there will be new ones.
    at += timedelta(days=5)
    client.put(f"/api/interviews/{row['id']}", json={"kind": "phone", "starts_at": at.isoformat()})
    assert titles(client) == []
    assert after(at - timedelta(hours=20))[1:] == [day.replace("Video", "Phone")]
    assert after(at - timedelta(minutes=50))[2:] == [
        "Phone interview soon: Data Engineer at Fabrikam"
    ]
    # Entered at the last minute: no reminder of what was just written.
    meet(client, app, now + timedelta(minutes=30))
    assert len(after(now)) == 3


def test_follow_up_on_its_day_in_the_users_time_zone(client, outbox):
    client.put("/api/automation/timezone", json={"timezone": "Asia/Kolkata"})
    app = add(client)
    url = f"/api/applications/{app['id']}"
    day = date(2030, 5, 6)
    client.patch(url, json={"follow_up_on": str(day), "follow_up_note": "Write to Jo"})
    reminders.remind(datetime(2030, 5, 6, 2, 29, tzinfo=UTC))  # 07:59 there
    assert titles(client) == []
    before = len(outbox(EMAIL))
    current = client.get("/api/email").json()["settings"]
    client.put("/api/email/settings", json=current | {"alert_reminders": False})
    reminders.remind(datetime(2030, 5, 6, 2, 31, tzinfo=UTC))
    assert titles(client) == ["Follow up: Data Engineer at Fabrikam"]
    tasks._send_due()
    assert len(outbox(EMAIL)) == before  # not by email, as the user wants
    done = client.post(f"{url}/followed-up").json()
    assert done["follow_up_on"] is None and kinds(done)[-1] == "followed_up"
    assert done["history"][0]["note"] == "Write to Jo" and titles(client) == []
    assert client.post(f"{url}/followed-up").status_code == 409


def test_emails_tell_about_sent_ones_and_changes(ana, outbox):  # noqa: F811
    app = add(ana)
    before = len(outbox(EMAIL))
    tasks.tick()
    old = datetime.now(UTC) - timedelta(minutes=6)
    with SessionLocal() as db:
        db.execute(update(Application).values(updated_at=old))
        db.commit()
    tasks.tick()
    assert len(outbox(EMAIL)) == before  # the user knows what they have entered
    with SessionLocal() as db:
        db.execute(update(Application).values(confirmed_by="website", updated_at=old))
        db.commit()
    tasks.tick(), tasks.tick()
    subjects = [m["Subject"] for m in outbox(EMAIL)[before:]]
    assert subjects == ["Application sent: Data Engineer at Fabrikam"]

    stage(ana, app, "assessment")
    meet(ana, app, datetime.now(UTC) + timedelta(days=2))
    ana.patch(f"/api/applications/{app['id']}", json={"follow_up_on": str(TODAY)})
    assert ana.post("/api/email/send-now").status_code == 202
    tasks._send_due()
    message = outbox(EMAIL)[-1]
    plain = message.get_body(("plain",)).get_content()
    assert "APPLICATION UPDATES" in plain and "Data Engineer at Fabrikam: Interview" in plain
    assert "COMING UP" in plain and "Video interview" in plain and "Follow up" in plain
    assert "Coming up" in message.get_body(("html",)).get_content()


def test_tracking_is_isolated_and_exported(new_user, ana):  # noqa: F811
    ben = new_user("ben@example.com")
    app = meet(ana, add(ana), datetime.now(UTC) + timedelta(days=2), notes="Bring ID")
    url, at = f"/api/applications/{app['id']}", datetime.now(UTC).isoformat()
    row = f"/api/interviews/{app['interviews'][0]['id']}"
    job = add_job()
    attempts = [
        ben.get(url),
        ben.patch(url, json={"notes": "x"}),
        ben.delete(url),
        ben.post(f"{url}/stage", json={"stage": "offer"}),
        ben.post(f"{url}/followed-up"),
        ben.post(f"{url}/interviews", json={"kind": "video", "starts_at": at}),
        ben.put(row, json={"kind": "video", "starts_at": at}),
        ben.delete(row),
        ben.post(f"/api/jobs/{job}/application/applied", json={"applied_on": str(TODAY)}),
    ]
    assert [r.status_code for r in attempts] == [404] * len(attempts)
    assert listed(ben) == {"items": [], "total": 0, "counts": {}, "countries": []}
    assert ben.get("/api/applications/upcoming").json() == []
    with zipfile.ZipFile(io.BytesIO(ana.get("/api/account/export").content)) as z:
        data = json.loads(z.read("data.json"))
    assert data["interviews"][0]["details"]["notes"] == "Bring ID"
    assert [e["kind"] for e in data["application_history"]].count("applied") == 1


@pytest.mark.parametrize("name", ["include_reminders", "alert_submissions", "alert_reminders"])
def test_email_choices_are_kept(client, name):
    now = client.get("/api/email").json()["settings"]
    assert now[name] is True
    assert client.put("/api/email/settings", json=now | {name: False}).status_code == 204
    assert client.get("/api/email").json()["settings"][name] is False
