"""Scenario 2: following companies finds, stores and updates their jobs."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from app.connectors.http import FetchError
from app.core.db import SessionLocal
from app.models import Company, CompanySource, DiscoveryRun, Job, UserCompany
from app.services.discovery.sync import sync_source
from tests.ats import ASHBY_JOB, GREENHOUSE_JOB, ashby_job


def follow(client, name: str, url: str | None = None, **extra) -> dict:
    body = {"companies": [{"name": name, "careers_url": url, **extra}]}
    r = client.post("/api/companies", json=body)
    assert r.status_code == 202, r.text
    return next(c for c in client.get("/api/companies").json() if c["name"] == name)


def let_time_pass() -> None:
    """Make every board due for another check."""
    with SessionLocal() as db:
        db.execute(update(CompanySource).values(last_checked_at=datetime(2026, 1, 1, tzinfo=UTC)))
        db.commit()


def run(client) -> dict:
    let_time_pass()
    r = client.post("/api/discovery-runs")
    assert r.status_code == 202, r.text
    return client.get("/api/discovery-runs").json()[0]


def titles(client, **params) -> list[str]:
    r = client.get("/api/jobs", params=params)
    assert r.status_code == 200, r.text
    return [j["title"] for j in r.json()["items"]]


BOARD = "https://jobs.ashbyhq.com/northwind-pay"


def test_five_companies_and_three_roles(client, ats):
    for token, title in [
        ("alpha", "Senior Backend Engineer"),
        ("beta", "Data Analyst"),
        ("gamma", "Product Designer"),
        ("delta", "Office Manager"),
        ("epsilon", "Back-End Engineer (m/f/d)"),
    ]:
        ats.ashby(token, ashby_job(token, title=title))
    client.patch(
        "/api/profile",
        json={
            "base_version": 1,
            "preferences": {
                "target_roles": ["Backend Engineer", "Data Analyst", "Product Designer"],
                "target_countries": ["DE"],
            },
        },
    )
    names = ["alpha", "beta", "gamma", "delta", "epsilon"]
    r = client.post(
        "/api/companies",
        json={
            "companies": [
                {"name": n.title(), "careers_url": f"https://jobs.ashbyhq.com/{n}"} for n in names
            ]
        },
    )
    assert r.json() == {"added": 5, "already_followed": 0}
    assert len(titles(client)) == 5
    assert sorted(titles(client, preferred=True)) == [
        "Back-End Engineer (m/f/d)",
        "Data Analyst",
        "Product Designer",
        "Senior Backend Engineer",
    ]
    assert client.get("/api/jobs/summary").json()["matching"] == 4


def test_job_details(client, ats):
    ats.ashby("northwind-pay", ASHBY_JOB)
    company = follow(client, "Northwind Pay", BOARD)
    assert (company["status"], company["open_jobs"]) == ("connected", 1)
    job = client.get("/api/jobs").json()["items"][0]
    detail = client.get(f"/api/jobs/{job['id']}").json()
    assert detail["countries"] == ["DE", "GB"]
    assert (detail["level"], detail["min_years"]) == ("senior", 5)
    assert detail["salary_max"] == "100000.00" and detail["salary_currency"] == "EUR"
    assert detail["preferred"] == ["Kafka"]
    assert detail["company_id"] == company["id"]
    assert detail["platform"] == "Ashby"
    assert client.get("/api/jobs/countries").json() == ["DE", "GB"]


def test_changed_closed_and_reopened_jobs(client, ats):
    ats.ashby("northwind-pay", ashby_job("1"), ashby_job("2", title="Accountant"))
    follow(client, "Northwind Pay", BOARD)
    ats.ashby("northwind-pay", ashby_job("1", title="Staff Backend Engineer"))
    result = run(client)
    assert result["status"] == "done"
    entry = result["companies"][0]
    assert [entry[k] for k in ("new", "changed", "closed", "open")] == [0, 1, 1, 1]
    assert titles(client) == ["Staff Backend Engineer"]
    closed = client.get("/api/jobs", params={"status": "closed"}).json()["items"][0]
    assert closed["title"] == "Accountant" and closed["closed_at"]

    ats.ashby("northwind-pay", ashby_job("1"), ashby_job("2", title="Accountant"))
    run(client)
    history = client.get(f"/api/jobs/{closed['id']}").json()["history"]
    assert [e["kind"] for e in history] == ["reopened", "closed"]
    assert client.get(f"/api/jobs/{closed['id']}").json()["closed_at"] is None


def test_an_empty_or_failing_board_does_not_close_jobs_at_once(client, ats):
    ats.ashby("northwind-pay", ashby_job("1"))
    follow(client, "Northwind Pay", BOARD)
    url = "https://api.ashbyhq.com/posting-api/job-board/northwind-pay"
    ats.answers[url] = FetchError("The job platform could not be reached.")
    failed = run(client)
    assert failed["status"] == "failed" and "reached" in failed["companies"][0]["error"]
    assert len(titles(client)) == 1
    assert client.get("/api/companies").json()[0]["sources"][0]["last_error"]

    ats.ashby("northwind-pay")
    run(client)
    assert len(titles(client)) == 1
    run(client)
    assert titles(client) == []


def test_repeated_postings_are_shown_once(client, ats):
    same = {"title": "Barista", "descriptionHtml": "<p>Coffee</p>"}
    ats.ashby(
        "northwind-pay",
        ashby_job("1", **same),
        ashby_job("2", **same),
        ashby_job("3", **same, location="Oslo"),  # another place is another job
    )
    follow(client, "Northwind Pay", BOARD)
    assert len(titles(client)) == 2
    # When the one that was shown closes, its copy takes over.
    ats.ashby("northwind-pay", ashby_job("2", **same), ashby_job("3", **same, location="Oslo"))
    run(client)
    assert len(titles(client)) == 2


def test_jobs_are_stored_once_and_seen_only_by_followers(new_user, ats):
    ats.ashby("northwind-pay", ASHBY_JOB)
    ats.ashby("secret-co", ashby_job("s", title="Spy"))
    ana, ben = new_user("ana@example.com"), new_user("ben@example.com")
    follow(ana, "Northwind Pay", BOARD, category="Dream job")
    calls = len(ats.calls)
    mine = follow(ben, "My own name for it", BOARD)
    assert len(ats.calls) == calls  # read for Ana a moment ago
    secret = follow(ana, "Secret Co", "https://jobs.ashbyhq.com/secret-co")
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Job)) == 2
        assert db.scalar(select(func.count()).select_from(Company)) == 2

    assert mine["category"] is None
    assert [j["company"] for j in ben.get("/api/jobs").json()["items"]] == ["My own name for it"]
    spy = next(j for j in ana.get("/api/jobs").json()["items"] if j["title"] == "Spy")
    base = f"/api/companies/{secret['id']}"
    attempts = [
        ben.get(f"/api/jobs/{spy['id']}"),
        ben.patch(base, json={"monitoring": False}),
        ben.post(f"{base}/retry"),
        ben.post(f"{base}/choose", json={"ats": "ashby", "token": "secret-co"}),
        ben.delete(base),
    ]
    assert [r.status_code for r in attempts] == [404] * 5
    assert ben.get("/api/jobs", params={"company": secret["id"]}).json()["total"] == 0
    assert ben.get("/api/discovery-runs").json() == []

    assert ana.delete(base).status_code == 204
    assert ana.get(f"/api/jobs/{spy['id']}").status_code == 404


def test_finding_a_company_by_name(client, ats):
    ats.greenhouse("lumen", "Lumen Labs", GREENHOUSE_JOB)
    assert follow(client, "Lumen Labs Inc.")["status"] == "connected"

    # Ashby does not say whose board it is, so the person has to confirm.
    ats.ashby("northwind-pay", ASHBY_JOB)
    company = follow(client, "Northwind Pay")
    assert company["status"] == "choose"
    assert company["candidates"][0]["sample_titles"] == ["Senior Backend Engineer"]
    base = f"/api/companies/{company['id']}"
    other = {"ats": "ashby", "token": "something-else"}
    assert client.post(f"{base}/choose", json=other).status_code == 409
    pick = {"ats": "ashby", "token": "northwind-pay"}
    assert client.post(f"{base}/choose", json=pick).status_code == 202
    assert len(titles(client, company=company["id"])) == 1

    # The platform names a different company.
    ats.greenhouse("harbor", "Harbor Freight Ltd", GREENHOUSE_JOB)
    assert follow(client, "Harbor")["status"] == "choose"
    assert follow(client, "Nobody")["status"] == "not_found"


def test_lookup_problems_are_explained_and_can_be_fixed(client, ats):
    ats.pages["https://shy.example/careers"] = 403
    shy = follow(client, "Shy", "https://shy.example/careers")
    assert shy["status"] == "error" and "does not let automated tools" in shy["status_message"]
    ats.pages["https://plain.example/"] = "<h1>We make tables</h1>"
    plain = follow(client, "Plain", "https://plain.example/")
    assert plain["status"] == "error" and "found no list of jobs" in plain["status_message"]
    missing = follow(client, "Typo", "https://jobs.ashbyhq.com/typo")
    assert missing["status"] == "error"
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Company)) == 0

    ats.ashby("northwind-pay", ASHBY_JOB)
    assert client.patch(f"/api/companies/{missing['id']}", json={"careers_url": BOARD}).is_success
    companies = {c["name"]: c for c in client.get("/api/companies").json()}
    assert companies["Typo"]["status"] == "connected"
    twin = follow(client, "Same board", BOARD)
    assert twin["status"] == "error" and "Typo" in twin["status_message"]
    r = client.post("/api/companies", json={"companies": [{"name": "typo"}]})
    assert r.json() == {"added": 0, "already_followed": 1}
    r = client.patch(f"/api/companies/{twin['id']}", json={"name": "TYPO"})
    assert r.status_code == 409


def test_only_monitored_companies_are_checked(client, ats):
    r = client.post("/api/discovery-runs")
    assert r.status_code == 409
    ats.ashby("northwind-pay", ASHBY_JOB)
    company = follow(client, "Northwind Pay", BOARD)
    # Checked a moment ago, so the platform is not asked again.
    calls = len(ats.calls)
    client.post("/api/discovery-runs")
    assert client.get("/api/discovery-runs").json()[0]["companies"][0]["skipped"]
    assert len(ats.calls) == calls
    client.patch(f"/api/companies/{company['id']}", json={"monitoring": False})
    assert client.post("/api/discovery-runs").status_code == 409
    assert len(titles(client)) == 1  # what was found stays


def test_a_company_is_connected_only_when_its_jobs_are_stored(client, ats, monkeypatch):
    seen = []

    def sync(source_id, board):
        seen.append(client.get("/api/companies").json()[0]["status"])
        return sync_source(source_id, board)

    monkeypatch.setattr("app.services.discovery.companies.sync_source", sync)
    ats.ashby("northwind-pay", ASHBY_JOB)
    company = follow(client, "Northwind Pay", BOARD)
    assert seen == ["pending"]
    assert (company["status"], company["open_jobs"]) == ("connected", 1)


def test_an_interrupted_run_does_not_block_the_next(client, ats):
    ats.ashby("northwind-pay", ASHBY_JOB)
    follow(client, "Northwind Pay", BOARD)
    with SessionLocal() as db:
        user_id = db.scalars(select(UserCompany.user_id)).one()
        db.add(DiscoveryRun(user_id=user_id, status="running", results=[]))
        db.commit()
    r = client.post("/api/discovery-runs")
    assert len(client.get("/api/discovery-runs").json()) == 1
    with SessionLocal() as db:
        db.execute(
            update(DiscoveryRun).values(attempt_started_at=datetime.now(UTC) - timedelta(hours=1))
        )
        db.commit()
    assert client.post("/api/discovery-runs").json()["id"] != r.json()["id"]
    assert [x["status"] for x in client.get("/api/discovery-runs").json()] == ["done", "failed"]


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"q": "backend berlin"}, ["Senior Backend Engineer"]),
        ({"q": "100%"}, []),
        ({"country": "IN"}, ["Data Analyst"]),
        ({"workplace": ["hybrid", "remote"]}, ["Data Analyst", "Senior Backend Engineer"]),
        ({"employment": "full_time"}, ["Senior Backend Engineer"]),
        ({"with_salary": True}, ["Senior Backend Engineer"]),
        ({"level": "senior"}, ["Senior Backend Engineer"]),
        ({"sort": "title", "page_size": 1, "page": 2}, ["Senior Backend Engineer"]),
    ],
)
def test_filters(client, ats, params, expected):
    ats.ashby("northwind-pay", ASHBY_JOB)
    ats.greenhouse("lumen", "Lumen", GREENHOUSE_JOB)
    follow(client, "Northwind Pay", BOARD)
    follow(client, "Lumen", "https://boards.greenhouse.io/lumen")
    assert sorted(titles(client, **params)) == expected


def test_preferred_salary(client, ats):
    pay = ASHBY_JOB["compensation"]["summaryComponents"][0]
    for job_id, high, currency in [("low", 50000, "EUR"), ("ok", 90000, "EUR"), ("usd", 1, "USD")]:
        component = {**pay, "minValue": None, "maxValue": high, "currencyCode": currency}
        ats.ashby(
            job_id, ashby_job(job_id, title=job_id, compensation={"summaryComponents": [component]})
        )
        follow(client, job_id, f"https://jobs.ashbyhq.com/{job_id}")
    salary = {"min_salary": 80000, "salary_currency": "EUR", "salary_period": "year"}
    r = client.patch("/api/profile", json={"base_version": 1, "preferences": salary})
    assert r.is_success, r.text
    assert sorted(titles(client, preferred=True)) == ["ok", "usd"]


def test_invalid_filters_are_refused(client):
    assert client.get("/api/jobs", params={"country": "Germany"}).status_code == 422
    assert client.get("/api/jobs", params={"page_size": 5000}).status_code == 422
