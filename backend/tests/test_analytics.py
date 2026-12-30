"""Analytics: numbers that can be traced back to what the user sees in the lists."""

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import update

from app.core.db import SessionLocal
from app.models import Application, ApplicationEvent, Job
from app.services.analytics import Sent, _month, _replay
from tests.test_applying import add_job, ana  # noqa: F401
from tests.test_tracking import TODAY, add, stage


def numbers(client, period: str = "12m") -> dict:
    r = client.get("/api/analytics", params={"period": period})
    assert r.status_code == 200, r.text
    return r.json()


def results(group: dict) -> tuple:
    return tuple(group[k] for k in ("sent", "replied", "interviewed", "offers"))


@pytest.mark.parametrize(
    ("kinds", "replied", "interviewed", "offer"),
    [
        (["applied"], False, False, False),
        (["applied", "withdrawn"], False, False, False),  # the company said nothing
        (["applied", "rejected"], True, False, False),
        (["applied", "interview", "rejected"], True, True, False),
        (["applied", "offer", "withdrawn"], True, True, True),
        (["applied", "offer", "interview"], True, True, False),  # corrected
        (["applied", "rejected", "applied"], False, False, False),  # corrected
        (["applied", "assessment", "offer", "applied", "assessment"], True, False, False),
    ],
)
def test_which_stages_count(kinds, replied, interviewed, offer):
    sent = Sent("A", "B", [], TODAY)
    _replay(sent, [(kind, TODAY) for kind in kinds])
    assert (sent.replied, sent.interviewed, "offer" in sent.reached) == (
        replied, interviewed, offer,
    )  # fmt: skip
    assert (sent.replied_on == TODAY) is replied


def test_months():
    assert _month(date(2026, 1, 31), 1) == date(2025, 12, 1)
    assert _month(date(2026, 12, 5), 11) == date(2026, 1, 1)


def test_nothing_yet(client):
    out = numbers(client)
    assert results(out["results"]) == (0, 0, 0, 0) and out["median_days_to_reply"] is None
    assert len(out["months"]) == 12 and not any(m["sent"] for m in out["months"])
    assert out["companies"] == out["countries"] == out["roles"] == [] and out["states"] == {}
    assert out["jobs"]["open"] == 0 and len(out["jobs"]["scores"]) == 10
    assert [m["month"] for m in numbers(client, "all")["months"]] == [f"{TODAY:%Y-%m}"]


def test_results_of_applications(ana):  # noqa: F811
    today = str(TODAY)
    a = add(ana, title="Senior Back-end Engineer", company="Fabrikam", countries=["DE", "IN"])
    stage(ana, a, "interview")
    stage(ana, a, "rejected")
    add(ana, title="Backend Engineer II", company="FABRIKAM", countries=["DE"])
    add(ana, title="Florist", company="Contoso")
    old = str(TODAY - timedelta(days=500))
    add(ana, title="Florist", company="Old", applied_on=old, stage="offer")

    out = numbers(ana)
    assert results(out["results"]) == (3, 1, 1, 0) and out["rejected"] == 1
    assert out["months"][-1] == {"month": today[:7], "sent": 3}
    assert [(c["name"], *results(c)) for c in out["companies"]] == [
        ("Fabrikam", 2, 1, 1, 0), ("Contoso", 1, 0, 0, 0),
    ]  # fmt: skip
    assert [(c["name"], c["sent"]) for c in out["countries"]] == [("DE", 2), ("IN", 1), (None, 1)]
    assert [(r["name"], r["sent"]) for r in out["roles"]] == [("Backend Engineer", 2), (None, 1)]
    assert out["states"] == {"applied": 2, "rejected": 1, "offer": 1}

    ever = numbers(ana, "all")
    assert results(ever["results"]) == (4, 2, 2, 1)
    assert ever["months"][0] == {"month": old[:7], "sent": 1}
    assert sum(m["sent"] for m in ever["months"]) == 4
    # Nobody said when these answers came, so they do not say how long companies take.
    assert ever["median_days_to_reply"] is None
    assert ana.get("/api/analytics", params={"period": "5y"}).status_code == 422


def test_days_to_a_reply(client):
    first = add(client, applied_on=str(TODAY - timedelta(days=10)))
    stage(client, first, "assessment", happened_on=str(TODAY - timedelta(days=4)))
    stage(client, first, "interview")  # the first reply counts
    second = add(client, applied_on=str(TODAY - timedelta(days=9)), title="Other")
    stage(client, second, "rejected", happened_on=str(TODAY))
    assert numbers(client, "all")["median_days_to_reply"] == 7.5


def test_open_jobs(ana):  # noqa: F811
    add_job("http://127.0.0.1:1/1", title="A", score=100, sponsorship="confirmed")
    add_job("http://127.0.0.1:1/2", title="B", score=70, countries=["DE", "NL"])
    add_job("http://127.0.0.1:1/3", title="C", score=95, eligibility="not_eligible")
    add_job("http://127.0.0.1:1/4", title="D", score=None, company="Other", sponsorship="likely")
    closed = add_job("http://127.0.0.1:1/5", title="E", company="Other")
    with SessionLocal() as db:
        db.execute(update(Job).where(Job.id == closed).values(closed_at=datetime.now(UTC)))
        db.commit()
    jobs = numbers(ana)["jobs"]
    assert jobs["open"] == 4 and jobs["not_scored"] == 1
    assert [b["jobs"] for b in jobs["scores"]] == [0] * 7 + [1, 0, 2]
    assert (jobs["scores"][9]["lowest"], jobs["scores"][9]["highest"]) == (90, 100)
    assert jobs["sponsorship"] == {"confirmed": 1, "unverified": 2, "likely": 1}
    assert jobs["companies"][0] == {
        "name": "Northwind Pay", "open": 3, "strong": 2, "confirmed": 1, "likely": 0,
    }  # fmt: skip
    assert [(c["name"], c["open"]) for c in jobs["countries"]] == [("DE", 4), ("NL", 1)]
    summary = ana.get("/api/jobs/summary").json()
    assert (summary["found_ever"], summary["found_today"], summary["open_jobs"]) == (5, 4, 4)


def test_jobs_show_their_application(ana):  # noqa: F811
    first, second = add_job(title="A"), add_job(title="B")
    r = ana.post(f"/api/jobs/{first}/application/applied", json={"applied_on": str(TODAY)})
    stage(ana, r.json(), "interview")
    titles = lambda **p: [j["title"] for j in ana.get("/api/jobs", params=p).json()["items"]]  # noqa: E731
    assert titles(application="sent") == ["A"] and titles(application="not_sent") == ["B"]
    shown = {j["id"]: j["application_state"] for j in ana.get("/api/jobs").json()["items"]}
    assert shown == {first: "interview", second: None}


def test_analytics_are_isolated(new_user, ana):  # noqa: F811
    ben = new_user("ben@example.com")
    job = add_job()
    stage(ana, add(ana), "offer")
    ana.post(f"/api/jobs/{job}/application/applied", json={"applied_on": str(TODAY)})
    out = numbers(ben, "all")
    assert out["results"]["sent"] == 0 and out["states"] == {} and out["jobs"]["open"] == 0
    # Ben follows the same company, and still sees nothing of what Ana did there.
    add_job("http://127.0.0.1:1/ben", email="ben@example.com", title="Mine")
    shown = {j["title"]: j["application_state"] for j in ben.get("/api/jobs").json()["items"]}
    assert set(shown.values()) == {None}
    assert numbers(ben)["companies"] == []


def test_many_applications_are_fast(client):
    app = add(client)
    with SessionLocal() as db:
        row = db.get_one(Application, app["id"])
        values = {
            c.name: getattr(row, c.name)
            for c in Application.__table__.columns
            if c.name not in ("id", "job_id")
        }
        db.execute(
            Application.__table__.insert(), [values | {"title": f"T{i}"} for i in range(1999)]
        )
        ids = db.query(Application.id).all()
        db.execute(
            ApplicationEvent.__table__.insert(),
            [
                {"user_id": row.user_id, "application_id": i, "kind": "interview", "by": "user"}
                for (i,) in ids
            ],
        )
        db.commit()
    start = datetime.now()
    out = numbers(client)
    assert results(out["results"]) == (2000, 2000, 2000, 0)
    assert datetime.now() - start < timedelta(seconds=3)
