"""Applications: the agent answers, checks, sends once, and says only what the website confirmed."""

import io
import json
import re
import threading
import time
import uuid
import zipfile
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.ai import claude
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import (
    Application,
    ApplicationAttempt,
    Company,
    CompanySource,
    Job,
    JobAnalysis,
    JobMatch,
    SavedAnswer,
    ShortlistedJob,
    User,
    UserCompany,
)
from app.schemas.applying import Answer, FormField
from app.schemas.profile import Preferences, ProfileDocument
from app.services.applying import automatic, drafts, service
from app.services.applying.agent import run as service_run
from app.services.applying.answers import Known, can_save, find, key_of, scope_of
from app.services.applying.decide import page_shows
from app.services.applying.questions import classify, depends_on_job
from app.services.discovery.describe import title_key
from app.worker import tasks
from tests.forms import PracticeSite
from tests.samples import pdf

needs_browser = pytest.mark.skipif(
    not get_settings().browser_path, reason="BROWSER_PATH is not set"
)
CV = pdf()
PROFILE = {
    "personal": {
        "full_name": "Ana Kovac",
        "phone": "+49 151 2345 6789",
        "location": "Berlin, Germany",
    },
    "work_authorization": {
        "country_of_residence": "DE",
        "authorized_countries": ["DE"],
        "requires_sponsorship": "no",
    },
    "experience": [
        {
            "company": "Northwind Pay",
            "title": "Backend Engineer",
            "start_date": "2021-03",
            "is_current": True,
            "highlights": ["Cut settlement latency by moving batch jobs to Kafka"],
        }
    ],
    "preferences": {"target_roles": ["Backend Engineer"], "open_to_relocation": True},
}


@pytest.fixture
def site():
    practice = PracticeSite()
    yield practice
    practice.close()


@pytest.fixture
def ana(client):
    """A user with a profile and a resume of their own."""
    r = client.patch("/api/profile", json={"base_version": 1, **PROFILE})
    assert r.status_code == 200, r.text
    r = client.post("/api/resumes", files={"file": ("Ana CV.pdf", CV)})
    assert r.status_code == 201, r.text
    return client


def settings(client, **changes) -> dict:
    now = client.get("/api/apply-settings").json()
    now.pop("sent_today"), now.pop("worker_running")
    r = client.put("/api/apply-settings", json=now | changes)
    assert r.status_code == 200, r.text
    return r.json()


def add_job(
    url: str = "http://127.0.0.1:1/none",
    email: str = "ana@example.com",
    title: str = "Senior Backend Engineer",
    company: str = "Northwind Pay",
    score: int | None = 90,
    **changes,
) -> str:
    """A job that the user follows, with its match."""
    with SessionLocal() as db:
        user_id = db.scalars(select(User.id).where(User.email == email)).one()
        found = db.scalar(select(Company).where(Company.name == company))
        if found is None:
            found = Company(name=company)
            db.add(found)
            db.flush()
        if not db.scalar(
            select(UserCompany.id).where(
                UserCompany.user_id == user_id, UserCompany.company_id == found.id
            )
        ):
            db.add(UserCompany(user_id=user_id, company_id=found.id, name=company))
        source = db.scalar(select(CompanySource).where(CompanySource.company_id == found.id))
        if source is None:
            source = CompanySource(company_id=found.id, ats="site", token=company)
            db.add(source)
            db.flush()
        match = {
            key: changes.pop(key, value)
            for key, value in (("eligibility", "eligible"), ("sponsorship", "unverified"))
        }
        values = {
            "external_id": url + title,
            "dedupe_key": (url + title)[-64:],
            "title": title,
            "title_key": title_key(title),
            "url": url,
            "apply_url": url,
            "locations": ["Berlin"],
            "countries": ["DE"],
            "description": "Build payments with Python and Kafka.",
        } | changes
        job = Job(source_id=source.id, company_id=found.id, **values)
        db.add(job)
        db.flush()
        db.add(
            JobMatch(
                user_id=user_id, job_id=job.id, profile_version_no=2, score=score, details={},
                **match,
            )
        )  # fmt: skip
        db.commit()
        return str(job.id)


def apply(client, job_id: str) -> dict:
    """Ask for an application. In tests the agent works before the answer is back."""
    r = client.post(f"/api/jobs/{job_id}/application")
    assert r.status_code == 202, r.text
    return client.get(f"/api/applications/{r.json()['id']}").json()


@needs_browser
def test_the_agent_applies_without_asking(ana, site):
    settings(ana, tailor=False)
    app = apply(ana, add_job(f"{site.url}/simple"))
    assert app["status"] == "submitted", app["message"]
    assert app["confirmed_by"] == "website"
    assert app["confirmation"]["reference"] == "NW-20417"
    assert "Thank you for applying" in app["confirmation"]["text"]
    assert [name for name, _ in site.sent] == ["simple"]
    data = site.sent[0][1]
    assert (data["name"], data["email"]) == ("Ana Kovac", "ana@example.com")
    assert data["resume"]["name"] == "Ana CV.pdf" and data["resume"]["size"] == len(CV)
    assert all(c["ok"] for c in app["checks"]) and len(app["checks"]) >= 6
    base = f"/api/applications/{app['id']}"
    assert ana.get(f"{base}/resume").content == CV
    for name in ("filled", "confirmation"):
        assert ana.get(f"{base}/picture/{name}").content.startswith(b"\xff\xd8")
    # Asking again does not send it again.
    assert apply(ana, app["job_id"])["status"] == "submitted"
    assert ana.post(f"{base}/retry").status_code == 409
    assert ana.post(f"{base}/cancel").status_code == 409
    assert len(site.sent) == 1
    # The user is told, and the export has everything.
    titles = [n["title"] for n in ana.get("/api/notifications").json()["items"]]
    assert "Application sent: Senior Backend Engineer at Northwind Pay" in titles
    with zipfile.ZipFile(io.BytesIO(ana.get("/api/account/export").content)) as z:
        saved = json.loads(z.read("data.json"))["applications"][0]
        assert saved["status"] == "submitted" and len(saved["files"]) == 3
        assert z.read(f"applications/{app['id']}/Ana CV.pdf") == CV


@needs_browser
def test_a_sent_application_stays_as_it_was(ana, site):
    settings(ana, tailor=False)
    sent = apply(ana, add_job(f"{site.url}/simple"))
    assert sent["status"] == "submitted", sent["message"]
    personal = PROFILE["personal"] | {"full_name": "Anna Novak"}
    change = {"base_version": 2, "personal": personal}
    r = ana.patch("/api/profile", json=change)
    assert r.status_code == 200, r.text
    resume = ana.get("/api/resumes").json()[0]["id"]
    new = {"file": ("New CV.pdf", pdf(["Anna Novak", "Skills", "Go"]))}
    assert ana.post(f"/api/resumes/{resume}/file", files=new).status_code == 201
    path = f"/api/applications/{sent['id']}"
    assert ana.get(path).json() == sent
    assert ana.delete(f"/api/resumes/{resume}").status_code == 204
    assert ana.get(f"{path}/resume").content == CV
    now = ana.get(path).json()
    assert (now["questions"], now["checks"]) == (sent["questions"], sent["checks"])
    assert len(site.sent) == 1


@needs_browser
def test_a_tailored_resume_is_made_and_sent(ana, site):
    app = apply(ana, add_job(f"{site.url}/behind-a-button"))
    assert app["status"] == "submitted", app["message"]
    assert app["resume"]["tailored"]
    assert site.sent[0][1]["resume"]["name"] == "Ana Kovac Resume.pdf"
    with SessionLocal() as db:
        row = db.scalars(select(ShortlistedJob)).one()
        assert row.status == "approved" and str(row.job_id) == app["job_id"]
    # Nobody is asked to approve it.
    unread = ana.get("/api/notifications", params={"unread_only": True}).json()["items"]
    assert not [n for n in unread if "approval" in n["title"]]


@needs_browser
def test_it_asks_only_for_what_is_missing_and_goes_on(ana, site):
    settings(ana, tailor=False)
    app = apply(ana, add_job(f"{site.url}/questions"))
    assert app["status"] == "needs_info"
    asked = {q["field"]["label"]: q for q in app["questions"] if q["open"]}
    assert set(asked) == {
        "What is your notice period?",
        "Why do you want to work here?",
        "I have read the privacy notice",
    }
    known = {q["field"]["label"]: q["value"] for q in app["questions"]}
    assert known["Are you legally authorized to work in Germany?"] == "Yes"
    assert known["Gender"] == "Prefer not to say"
    assert not known["Keep my data for future opportunities"]
    assert site.sent == []

    base = f"/api/applications/{app['id']}/answers"
    key = {label: q["field"]["key"] for label, q in asked.items()}
    notice = {"key": key["What is your notice period?"], "value": "Two months", "save": True}
    r = ana.put(base, json={"answers": [notice]})
    assert r.json()["status"] == "needs_info" and r.json()["open_questions"] == 2
    rest = [
        {"key": key["Why do you want to work here?"], "value": "I like payments."},
        {"key": key["I have read the privacy notice"], "value": True},
    ]
    assert ana.put(base, json={"answers": rest}).status_code == 200
    app = ana.get(f"/api/applications/{app['id']}").json()
    assert app["status"] == "submitted", app["message"]
    data = site.sent[0][1]
    assert data["notice"] == "Two months" and data["why"] == "I like payments."
    assert data["auth"] == "1" and data["privacy"] == "on" and "pool" not in data
    assert data["heard"] == ""  # optional and unknown stays empty

    # The next form with the same question does not ask again.
    settings(ana, accept_statements=True)
    other = add_job(f"{site.url}/questions", company="Fabrikam")
    app = apply(ana, other)
    assert [q["field"]["label"] for q in app["questions"] if q["open"]] == [
        "Why do you want to work here?"
    ]
    with SessionLocal() as db:
        assert "Two months" not in str(
            db.connection().exec_driver_sql("SELECT value FROM application_answers").all()
        )


@needs_browser
def test_a_long_name_is_split_once_and_answers_stay_with_their_job(ana, site):
    settings(ana, tailor=False)
    personal = PROFILE["personal"] | {"full_name": "Ana Maria Kovac"}
    body = {"base_version": 2, "personal": personal}
    assert ana.patch("/api/profile", json=body).status_code == 200
    app = apply(ana, add_job(f"{site.url}/names"))
    other = apply(ana, add_job(f"{site.url}/names", company="Fabrikam"))
    asked = {q["field"]["label"]: q for q in app["questions"] if q["open"]}
    assert [q["value"] for q in asked.values()] == ["Ana Maria", "Kovac", None]
    assert "split" in asked["First Name"]["note"]
    assert not any(q["can_save"] for q in asked.values())
    values = ("Ana", "Maria Kovac", "Yes")
    answers = [
        {"key": q["field"]["key"], "value": v, "save": True}
        for q, v in zip(asked.values(), values, strict=True)
    ]
    r = ana.put(f"/api/applications/{app['id']}/answers", json={"answers": answers})
    assert r.status_code == 200, r.text
    data = site.sent[0][1]
    assert (data["first"], data["last"], data["office"]) == ("Ana", "Maria Kovac", "Yes")
    profile = ana.get("/api/profile").json()
    assert profile["version_no"] == 4
    assert profile["profile"]["personal"]["last_name"] == "Maria Kovac"
    assert ana.get("/api/answers").json()["saved"] == []

    # The application that was already waiting shows the names, and the next one does not ask.
    waiting = ana.get(f"/api/applications/{other['id']}").json()["questions"]
    assert [q["value"] for q in waiting if q["open"]] == ["Ana", "Maria Kovac", None]
    third = apply(ana, add_job(f"{site.url}/names", company="Contoso"))
    assert [q["field"]["label"][:14] for q in third["questions"] if q["open"]] == ["This is an off"]

    # Pressing send is all that is left there.
    again = [{"key": q["field"]["key"], "value": q["value"] or "No"} for q in waiting if q["open"]]
    ana.put(f"/api/applications/{other['id']}/answers", json={"answers": again})
    assert site.sent[-1][1]["office"] == "No" and len(site.sent) == 2

    # Another full name does not keep the old split.
    personal = profile["profile"]["personal"] | {"full_name": "Ana Novak"}
    ana.patch("/api/profile", json={"base_version": 4, "personal": personal})
    assert ana.get("/api/profile").json()["profile"]["personal"]["last_name"] is None


@pytest.mark.parametrize(
    ("question", "here_only"),
    [
        ("Are you happy to work from our Berlin office 3 days a week?", True),
        ("This role is hybrid. Does that work for you?", True),
        ("Are you comfortable with this requirement?", True),
        ("Are you able to commute to Paddington?", True),
        ("What is your notice period for this role?", False),
        ("What are your salary expectations for this role?", False),
        ("Do you have experience with Python?", False),
    ],
)
def test_answers_about_one_job_are_not_sent_for_another(question, here_only):
    f = classify(FormField(key="a", label=question, kind="text", required=True))
    assert depends_on_job(f) is here_only and can_save(f) is not here_only
    # Also one that was kept by an earlier version or typed into the answer bank.
    known = Known("", ProfileDocument(), Preferences(), ["DE"])
    where = scope_of(f, known)
    known.saved = [
        SavedAnswer(id=uuid.uuid4(), key=key_of(f.topic, question, where), topic=f.topic,
                    question=question, countries=",".join(where), value={"value": "Yes"})
    ]  # fmt: skip
    found = find(f, known)
    assert found.value == "Yes" and found.check is here_only


@needs_browser
def test_several_pages_custom_lists_and_questions_that_appear(ana, site):
    settings(ana, tailor=False)
    app = apply(ana, add_job(f"{site.url}/pages"))
    assert app["status"] == "submitted", [q for q in app["questions"] if q["open"]]
    data = site.sent[0][1]
    assert data["country"] == "Germany" and data["move"] == "Yes"
    assert "Berlin" in data["city"]


@needs_browser
@pytest.mark.parametrize(
    ("form", "status", "said", "sent"),
    [
        ("spam", "by_hand", "flagged as possible spam", 1),
        ("bad-phone", "needs_info", "valid phone number", 0),
        ("account", "by_hand", "create an account", 0),
        ("other-job", "by_hand", "does not mention", 0),
        ("diploma", "by_hand", "Copy of your diploma", 0),
        ("gone", "by_hand", "no longer exists", 0),
    ],
)
def test_nothing_is_claimed_that_the_website_did_not_say(ana, site, form, status, said, sent):
    settings(ana, tailor=False)
    app = apply(ana, add_job(f"{site.url}/{form}"))
    assert app["status"] == status, app["message"]
    assert said in app["message"]
    assert app["submitted_at"] is None and app["confirmation"] is None
    assert len(site.sent) == sent
    if status == "by_hand":
        assert ["Email", "ana@example.com"] in app["details"]


@needs_browser
def test_an_unclear_result_is_never_sent_twice(ana, site, monkeypatch):
    monkeypatch.setattr("app.services.applying.agent.ANSWER_SECONDS", 3)
    settings(ana, tailor=False)
    app = apply(ana, add_job(f"{site.url}/silent"))
    assert app["status"] == "unclear" and len(site.sent) == 1
    base = f"/api/applications/{app['id']}"
    assert ana.post(f"{base}/retry").status_code == 409
    assert apply(ana, app["job_id"])["status"] == "unclear"
    assert len(site.sent) == 1
    r = ana.post(f"{base}/outcome", json={"sent": True}).json()
    assert r["status"] == "submitted" and r["confirmed_by"] == "user"


@needs_browser
def test_the_user_solves_a_check_and_the_agent_goes_on(ana, site, outbox):
    settings(ana, tailor=False)
    job_id = add_job(f"{site.url}/challenge")
    result: dict = {}
    thread = threading.Thread(target=lambda: result.update(apply(ana, job_id)))
    thread.start()
    app = {}
    for _ in range(150):
        time.sleep(0.2)
        app = ana.get(f"/api/jobs/{job_id}/application").json() or {}
        if app.get("status") not in (None, "queued", "running"):
            break
    assert app["status"] == "needs_you", app
    assert site.sent == []
    base = f"/api/applications/{app['id']}"
    tasks.queue.queue_application_alerts(datetime.now(UTC))
    tasks._send_due()
    assert "wants to see a person" in outbox("ana@example.com")[-1]["Subject"]
    picture = b""
    for _ in range(40):
        r = ana.get(f"{base}/live")
        if r.status_code == 200:
            picture = r.content
            break
        time.sleep(0.2)
    assert picture.startswith(b"\xff\xd8")
    click = {"events": [{"kind": "click", "x": 300 / 1100, "y": 300 / 900}]}
    assert ana.post(f"{base}/live", json=click).status_code == 204
    thread.join(60)
    assert result["status"] == "submitted", result
    assert len(site.sent) == 1
    assert ana.get(f"{base}/live").status_code == 409


def wait_for(client, job_id: str, *states: str) -> dict:
    app = {}
    for _ in range(150):
        time.sleep(0.2)
        app = client.get(f"/api/jobs/{job_id}/application").json() or {}
        if app.get("status") in states:
            return client.get(f"/api/applications/{app['id']}").json()
    raise AssertionError(app)


@needs_browser
def test_the_user_enters_the_emailed_code(ana, site, outbox):
    settings(ana, tailor=False)
    job_id = add_job(f"{site.url}/code")
    thread = threading.Thread(target=lambda: apply(ana, job_id))
    thread.start()
    app = wait_for(ana, job_id, "needs_you")
    assert app["wants_code"] and "sent a code to your email" in app["message"]
    titles = [n["title"] for n in ana.get("/api/notifications").json()["items"]]
    assert "Northwind Pay needs a code: Senior Backend Engineer" in titles
    tasks.queue.queue_application_alerts(datetime.now(UTC))
    tasks._send_due()
    assert outbox("ana@example.com")[-1]["Subject"].startswith("Enter a code: Senior Backend")
    # The queue does not wait for it.
    other = apply(ana, add_job(f"{site.url}/simple", company="Fabrikam"))
    assert other["status"] == "submitted"
    live = f"/api/applications/{app['id']}/live"
    code = {"events": [{"kind": "code", "text": " AB1-2CD "}]}
    assert ana.post(live, json=code).status_code == 204
    thread.join(60)
    done = ana.get(f"/api/applications/{app['id']}").json()
    assert done["status"] == "submitted" and not done["wants_code"], done["message"]
    assert [name for name, _ in site.sent] == ["simple", "code"]


@needs_browser
def test_what_needs_a_person_is_set_aside(ana, site, monkeypatch, outbox):
    settings(ana, tailor=False)
    monkeypatch.setattr("app.services.applying.agent.MOST_WAITING", 2)  # none for the agent alone
    add_job(f"{site.url}/code", score=95)
    add_job(f"{site.url}/questions", score=94, company="Fabrikam")
    add_job(f"{site.url}/simple", score=93, company="Contoso")
    with SessionLocal() as db:
        user_id = db.scalars(select(User.id)).one()
    settings(ana, automatic=True, min_score=80, daily_limit=1)
    for _ in range(3):
        automatic.apply_for(user_id)
        while (claimed := service.claim()) is not None:
            service_run(claimed)
    # Neither used up the limit of one a day.
    assert statuses() == {"failed": 1, "needs_info": 1, "submitted": 1}
    rows = ana.get("/api/applications", params={"state": "needs_you"}).json()["items"]
    code = next(r for r in rows if r["company"] == "Northwind Pay")
    assert "sent you a code by email" in code["message"] and "try again" in code["message"]
    with SessionLocal() as db:
        db.execute(update(Application).values(updated_at=datetime.now(UTC) - timedelta(minutes=6)))
        db.commit()
    before = len(outbox("ana@example.com"))
    tasks.tick()
    assert [m["Subject"] for m in outbox("ana@example.com")[before:]] == [
        "Application sent: Senior Backend Engineer at Contoso"
    ]
    # Started by the user, there is a place for it.
    path = f"/api/applications/{code['application_id']}"
    thread = threading.Thread(target=lambda: ana.post(f"{path}/retry"))
    thread.start()
    wait_for(ana, code["job_id"], "needs_you")
    code = {"events": [{"kind": "code", "text": "AB12CD"}]}
    ana.post(f"{path}/live", json=code)
    thread.join(60)
    assert ana.get(path).json()["status"] == "submitted"


def test_one_setup_answers_the_usual_questions(client):
    prefs = {"target_countries": ["DE", "GB"], "target_roles": ["Engineer"]}
    r = client.patch("/api/profile", json={"base_version": 1, "preferences": prefs})
    assert r.status_code == 200
    now = client.get("/api/apply-setup").json()
    assert now.pop("missing") == 9 + 4
    now |= {
        "first_name": "Ana", "last_name": "Maria Kovac", "phone": "+49 151 2345678",
        "location": "Berlin", "country_of_residence": "DE", "relocation": True,
        "notice_period": "Two months", "start_date": "In March", "how_heard": "Your website",
        "countries": [
            {"country": "DE", "permission": "free", "salary": "80000 EUR"},
            {"country": "GB", "permission": "sponsor", "salary": "70000 GBP"},
        ],
    }  # fmt: skip
    r = client.put("/api/apply-setup", json=now)
    assert r.status_code == 200 and r.json() == now | {"missing": 0}, r.text
    # Saving the same again changes nothing.
    version = client.get("/api/profile").json()["version_no"]
    client.put("/api/apply-setup", json=now)
    assert client.get("/api/profile").json()["version_no"] == version

    with SessionLocal() as db:
        user = db.scalars(select(User)).one()

        def says(question: str, country: str, options: list[str] | None = None):
            known = service.known_for(db, user, [country])
            kind = "select" if options else "text"
            f = classify(FormField(key="a", label=question, kind=kind, options=options or []))
            found = find(f, known)
            return None if found.check else found.value

        assert says("Are you legally authorized to work in this country?", "DE") == "Yes"
        assert says("Are you legally authorized to work in this country?", "GB") == "No"
        assert says("Will you require visa sponsorship?", "DE") == "No"
        assert says("Will you now or in the future require sponsorship?", "GB") == "Yes"
        assert says("Can you work in the UK without visa sponsorship?", "GB") == "No"
        assert says("Can you work here without sponsorship?", "DE") == "Yes"
        choices = ["Yes, I need sponsorship", "No, I do not"]
        assert says("Do you require sponsorship?", "GB", choices) == choices[0]
        # Asked in a way that could be misread, so the user is asked.
        assert says("Are you authorized to work, or do you need sponsorship?", "GB") is None
        assert says("Are you unable to work without sponsorship?", "GB") is None
        assert says("What salary do you expect? Salary in EUR", "DE") == "80000 EUR"
        assert says("What is your current annual salary?", "DE") is None
        assert says("When could you start?", "GB") == "In March"

    now["countries"][1] |= {"permission": None, "salary": None}
    assert client.put("/api/apply-setup", json=now).json()["countries"][1]["salary"] is None
    left = {a["question"] for a in client.get("/api/answers").json()["saved"]}
    assert not any("United Kingdom" in q for q in left) and len(left) == 7


@needs_browser
def test_nobody_solves_the_check(ana, site, monkeypatch):
    monkeypatch.setattr(get_settings(), "browser_wait_minutes", 0)
    settings(ana, tailor=False)
    app = apply(ana, add_job(f"{site.url}/challenge"))
    assert app["status"] == "unclear" and site.sent == []


def test_what_stops_an_application_before_it_starts(ana, monkeypatch):
    monkeypatch.setattr(service, "claim", lambda: None)
    closed = add_job(closed_at=datetime.now(UTC))
    r = ana.post(f"/api/jobs/{closed}/application")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "job_closed"


def test_the_same_job_under_two_postings(ana):
    first, second = add_job("http://127.0.0.1:1/a"), add_job("http://127.0.0.1:1/b")
    one = apply(ana, first)
    assert one["status"] == "by_hand"  # nothing answers there
    ana.post(f"/api/applications/{one['id']}/outcome", json={"sent": True})
    two = apply(ana, second)
    assert two["status"] == "failed" and "already applied" in two["message"]


def queue_only(monkeypatch) -> None:
    """The agent does not start, as if the background service was busy."""
    monkeypatch.setattr(tasks.apply_waiting, "run", lambda: None)
    monkeypatch.setattr("app.services.applying.service.MOST_RUNNING", 0)


def statuses() -> dict[str, int]:
    with SessionLocal() as db:
        found = db.scalars(select(Application.status)).all()
    return {s: found.count(s) for s in found}


def test_cancel_and_lost_workers(ana, monkeypatch):
    queue_only(monkeypatch)
    app = apply(ana, add_job())
    assert app["status"] == "queued"
    base = f"/api/applications/{app['id']}"
    assert ana.post(f"{base}/cancel").json()["status"] == "cancelled"
    assert ana.post(f"{base}/retry").json()["status"] == "queued"

    monkeypatch.setattr("app.services.applying.service.MOST_RUNNING", 1)
    now = datetime.now(UTC)
    app_id = service.claim(now)
    assert str(app_id) == app["id"] and service.claim(now) is None
    # The worker dies before it pressed the button: start again.
    assert service.claim(now + timedelta(minutes=10)) == app_id
    # It dies after that: never send again.
    with SessionLocal() as db:
        user_id = db.scalars(select(Application.user_id)).one()
        db.add(ApplicationAttempt(user_id=user_id, application_id=app_id, sent_at=now))
        db.commit()
    assert ana.post(f"{base}/cancel").json()["detail"]["code"] == "being_sent"
    assert service.claim(now + timedelta(minutes=30)) is None
    assert ana.get(base).json()["status"] == "unclear"


def test_automatic_applying_keeps_to_its_limits(ana, monkeypatch):
    queue_only(monkeypatch)
    for i in range(4):
        add_job(f"http://127.0.0.1:1/{i}", title=f"Backend Engineer {'ABCD'[i]}", score=95 - i)
    add_job("http://127.0.0.1:1/low", company="Low", score=70)
    add_job("http://127.0.0.1:1/no", company="No", eligibility="not_eligible")
    add_job("http://127.0.0.1:1/visa", company="Visa", eligibility="needs_sponsorship")
    add_job("http://127.0.0.1:1/likely", company="Likely", score=81,
            eligibility="needs_sponsorship", sponsorship="confirmed")  # fmt: skip
    add_job("http://127.0.0.1:1/chef", company="Bakery", title="Pastry Chef")
    with SessionLocal() as db:
        user_id = db.scalars(select(User.id)).one()
    assert automatic.apply_for(user_id) == 0 and statuses() == {}  # off until switched on

    out = settings(ana, automatic=True, min_score=80, daily_limit=2)
    assert statuses() == {"queued": 2} and out["automatic"]
    names = {a["title"] for a in ana.get("/api/applications").json()["items"]}
    assert names == {"Backend Engineer A", "Backend Engineer B"}
    assert automatic.apply_for(user_id) == 0  # the day is full

    settings(ana, daily_limit=20)
    # One more of the same company, as three is the most, and the sponsor.
    assert automatic.apply_for(user_id) == 2
    settings(ana, company_limit=4)
    assert automatic.apply_for(user_id) == 1
    settings(ana, automatic=False)
    assert statuses() == {"cancelled": 5}
    assert automatic.apply_for(user_id) == 0


def test_the_user_chooses_how_visas_count(ana, monkeypatch):
    queue_only(monkeypatch)
    now = ana.get("/api/profile").json()
    work = now["profile"]["work_authorization"] | {
        "requires_sponsorship": "yes",
        "authorized_countries": ["IN"],
    }
    body = {"base_version": now["version_no"], "work_authorization": work}
    assert ana.patch("/api/profile", json=body).status_code == 200

    def posting(company: str, *signals: str, **changes) -> str:
        values = {"eligibility": "needs_verification", "sponsorship": "likely", "score": 81}
        made = add_job(f"http://127.0.0.1:1/{company}", company=company, **values | changes)
        statements = [{"signal": s, "quote": "x", "country": None} for s in signals]
        with SessionLocal() as db:
            requirements = {"statements": statements}
            db.add(JobAnalysis(job_id=uuid.UUID(made), source_hash="x", requirements=requirements))
            db.commit()
        return made

    silent = posting("Silent")
    others = [
        posting("Clearance", "requires_clearance"),
        posting("Citizens", "requires_citizenship"),
        posting("Permit", "requires_authorization", "may_offer"),
        posting("Refuses", "refuses", eligibility="not_eligible", sponsorship="unavailable"),
        posting("Nowhere", countries=[]),
        posting("Unknown", sponsorship="unverified"),
    ]
    chef = posting("Bakery", score=60, title="Pastry Chef")
    blank = posting("Blank", score=None)
    why = lambda job: ana.get(f"/api/jobs/{job}/automatic").json()  # noqa: E731
    assert why(silent)["state"] == "off"

    settings(ana, automatic=True, daily_limit=50)
    assert statuses() == {}
    out = why(silent)
    assert out["state"] == "skipped" and out["visa"]
    assert out["reasons"] == ["You need a visa, and sponsorship is likely but not confirmed."]
    assert len(why(chef)["reasons"]) == 3  # the title, the score and the visa

    with SessionLocal() as db:
        user_id = db.scalars(select(User.id)).one()
    assert user_id not in automatic.due(datetime.now(UTC))
    settings(ana, visa_rule="likely")
    assert user_id in automatic.due(datetime.now(UTC))  # new limits count within a minute
    assert why(silent)["state"] == "next"
    assert automatic.apply_for(user_id) == 1
    assert why(silent)["state"] == "done"
    assert all(why(job)["state"] == "skipped" for job in others)

    settings(ana, visa_rule="any")
    assert automatic.apply_for(user_id) == len(others)
    assert why(blank)["state"] == "skipped"
    settings(ana, min_score=0)
    assert automatic.apply_for(user_id) == 1  # the one without a score, and never the chef
    assert len(why(chef)["reasons"]) == 1


def test_automatic_applying_needs_roles_and_a_resume(client, ana):
    version = ana.get("/api/profile").json()["version_no"]
    ana.patch("/api/profile", json={"base_version": version, "preferences": {"target_roles": []}})
    now = ana.get("/api/apply-settings").json()
    now.pop("sent_today"), now.pop("worker_running")
    r = ana.put("/api/apply-settings", json=now | {"automatic": True})
    assert r.json()["detail"]["code"] == "no_roles"


def test_answer_bank(client):
    add = lambda q, v, c=(): client.post(  # noqa: E731
        "/api/answers", json={"question": q, "value": v, "countries": list(c)}
    )
    r = add("What is your notice period?", "Two months")
    assert r.status_code == 201 and r.json()["topic"] == "notice_period"
    assert add("What is your gender?", "x").json()["detail"]["code"] == "personal"
    assert add("What is your passport number?", "x").json()["detail"]["code"] == "secret"
    assert add("Email", "x@example.com").json()["detail"]["code"] == "in_profile"
    salary = "What are your salary expectations?"
    assert add(salary, "80000 EUR").json()["detail"]["code"] == "country_needed"
    assert add(salary, "80000 EUR", ["DE"]).status_code == 201
    # The same question in other words is the same answer.
    assert add("Notice period", "One month").json()["id"] == r.json()["id"]
    bank = client.get("/api/answers").json()
    assert len(bank["saved"]) == 2 and "What is your notice period?" not in bank["suggested"]
    url = f"/api/answers/{r.json()['id']}"
    body = {"question": "Notice period", "value": "None", "countries": []}
    assert client.put(url, json=body).json()["value"] == "None"
    assert client.delete(url).status_code == 204 and client.delete(url).status_code == 404


def test_applications_are_isolated(new_user, ana, monkeypatch):
    queue_only(monkeypatch)
    ben = new_user("ben@example.com")
    job_id = add_job()
    app = apply(ana, job_id)
    answer = ana.post("/api/answers", json={"question": "Notice period", "value": "x"}).json()
    base = f"/api/applications/{app['id']}"
    attempts = [
        ben.get(base),
        ben.post(f"{base}/retry"),
        ben.post(f"{base}/cancel"),
        ben.post(f"{base}/outcome", json={"sent": True}),
        ben.put(f"{base}/answers", json={"answers": [{"key": "a", "value": "x"}]}),
        ben.get(f"{base}/live"),
        ben.post(f"{base}/live", json={"events": [{"kind": "text", "text": "x"}]}),
        ben.get(f"{base}/picture/filled"),
        ben.get(f"{base}/resume"),
        ben.post(f"/api/jobs/{job_id}/application"),
        ben.delete(f"/api/answers/{answer['id']}"),
        ben.put(f"/api/answers/{answer['id']}", json={"question": "Notice", "value": "y"}),
    ]
    assert [r.status_code for r in attempts] == [404] * len(attempts)
    assert ben.get("/api/applications").json()["items"] == []
    assert ben.get(f"/api/jobs/{job_id}/application").json() is None
    assert ben.get("/api/answers").json()["saved"] == []
    assert ana.get(base).json()["status"] == "queued"


def test_emails_about_applications(ana, outbox):
    app = apply(ana, add_job())
    assert app["status"] == "by_hand"
    before = len(outbox("ana@example.com"))
    tasks.tick()
    assert len(outbox("ana@example.com")) == before  # collected for five minutes first
    with SessionLocal() as db:
        db.execute(update(Application).values(updated_at=datetime.now(UTC) - timedelta(minutes=6)))
        db.commit()
    tasks.tick()
    tasks.tick()
    mails = outbox("ana@example.com")[before:]
    assert [m["Subject"] for m in mails] == [
        "Your application needs you: Senior Backend Engineer at Northwind Pay"
    ]
    assert f"/applications/{app['id']}" in mails[0].get_body(("plain",)).get_content()
    assert ana.post("/api/email/send-now").status_code == 202
    tasks._send_due()
    digest = outbox("ana@example.com")[-1].get_body(("plain",)).get_content()
    assert "APPLICATIONS WAITING FOR YOU" in digest
    token = re.search(r"token=(\S+)", mails[0].get_body(("plain",)).get_content())[1]
    assert (
        ana.post("/api/email/unsubscribe", json={"token": token, "stop": "alerts"}).status_code
        == 204
    )
    assert ana.get("/api/email").json()["settings"]["alert_applications"] is False


def ask(label: str, kind: str = "textarea") -> FormField:
    return classify(FormField(key=label[:10], label=label, kind=kind, required=True))


def test_written_answers_are_checked_a_second_time(ana, monkeypatch):
    from app.services.matching.service import load_person

    with SessionLocal() as db:
        person = load_person(db, db.scalars(select(User.id)).one())
    job = Job(title="Backend Engineer", description="Kafka and Terraform", locations=["Berlin"])
    questions = [ask("Describe your experience with Kafka"), ask("Describe a project you led")]
    verdicts = {"0": True, "1": False}
    texts = {"0": "I moved batch jobs to Kafka at Northwind Pay.", "1": "I led a big project."}

    def structured(system, data, model):
        if system is drafts.CHECK:
            assert {a["id"] for a in data["answers"]} == {"0", "1"}
            return model.model_validate(
                {"verdicts": [{"id": i, "supported": v} for i, v in verdicts.items()]}
            )
        return model.model_validate(
            {"replies": [{"id": i, "answer": t, "evidence": None} for i, t in texts.items()]}
        )

    monkeypatch.setattr(claude, "is_configured", lambda: True)
    monkeypatch.setattr(claude, "structured", structured)

    def run() -> list[Answer]:
        out = drafts.prepare(questions, job, person, [])
        return [out[q.key] for q in questions]

    assert [a.check for a in run()] == [False, True]
    # A skill that only the posting has is always shown to the user, whatever Claude says.
    texts["0"] = "I know Kafka and Terraform."
    assert [a.check for a in run()] == [True, True]


def test_the_page_has_to_be_about_the_job():
    assert page_shows("Senior Backend Engineer (m/f/d)", "Join us: Senior Backend Engineer, Berlin")
    assert not page_shows("Senior Backend Engineer", "Pastry Chef in Berlin. Apply now.")
