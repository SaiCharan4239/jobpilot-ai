"""Scenarios 4 and 5: match scores with explanations, and sponsorship evidence."""

import json
from datetime import date
from types import SimpleNamespace

import numpy as np
import pytest
from sqlalchemy import select

from app.ai import claude as claude_api
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.models import JobAnalysis, JobMatch, SponsorRegister
from app.schemas.profile import ProfileDocument
from app.services.matching import claude, service
from app.services.matching.person import years_of_experience
from app.services.matching.skills import find_skills, mentions
from app.services.visa import registers
from app.services.visa.classify import classify
from app.services.visa.statements import Statement, find_statements
from tests.ats import ASHBY_JOB, ashby_job
from tests.test_discovery import BOARD, follow

PROFILE = {
    "personal": {"full_name": "Ana Kovac", "headline": "Backend Engineer", "nationality": "HR"},
    "experience": [
        {
            "company": "Northwind Pay",
            "title": "Backend Engineer",
            "start_date": "01/2019",
            "end_date": "12/2024",
            "highlights": ["Built payment APIs in Python"],
        }
    ],
    "education": [{"degree": "BSc", "specialization": "Computer Science"}],
    "skills": {"technical": ["Python", "Postgres", "Underwater basket weaving"], "functional": []},
    "work_authorization": {
        "country_of_residence": "HR",
        "authorized_countries": ["HR", "DE"],
        "requires_sponsorship": "depends",
    },
    "preferences": {
        "target_roles": ["Backend Engineer"],
        "target_countries": ["DE", "GB"],
        "experience_level": "senior",
    },
}


def save(client, **changes) -> dict:
    version = client.get("/api/profile").json()["version_no"]
    r = client.patch("/api/profile", json={"base_version": version, **changes})
    assert r.is_success, r.text
    return r.json()


def posting(text: str, title: str = "Senior Backend Engineer", country: str = "Germany") -> dict:
    return ashby_job(
        "1",
        title=title,
        descriptionHtml=text,
        address={"postalAddress": {"addressCountry": country}},
        secondaryLocations=[],
    )


def only_job(client) -> dict:
    items = client.get("/api/jobs").json()["items"]
    assert len(items) == 1
    return client.get(f"/api/jobs/{items[0]['id']}").json()


REQUIREMENTS = (
    "<h2>Requirements</h2><ul><li>4 years of experience with Python and PostgreSQL</li>"
    "<li>Kafka</li><li>Bachelor's degree</li></ul><h2>Nice to have</h2><ul><li>Docker</li></ul>"
)


def test_score_is_explained(client, ats):
    save(client, **PROFILE)
    ats.ashby("northwind-pay", posting(REQUIREMENTS))
    follow(client, "Northwind Pay", BOARD)
    match = only_job(client)["match"]
    assert match["skills_matched"] == ["Python", "PostgreSQL"]
    assert match["missing_skills"] == ["Kafka"]
    parts = {p["criterion"]: p for p in match["parts"]}
    assert {k: p["weight"] for k, p in parts.items()} == {
        "skills": 30,
        "experience": 25,
        "education": 10,
        "role": 15,
        "location": 10,
        "seniority": 10,
    }
    assert parts["skills"]["score"] == 71  # 2 of 3.5 weighted skills, where 80% is full marks
    assert parts["experience"]["score"] == 100 and "you have 6 years" in parts["experience"]["text"]
    assert parts["education"]["score"] == 100
    expected = sum(p["weight"] * p["score"] for p in parts.values()) / 100
    assert match["job_match_score"] == round(expected)
    assert match["category"] == "excellent"
    assert match["eligibility_status"] == "eligible"


def test_weights_can_be_changed(client, ats):
    save(client, **PROFILE)
    ats.ashby("northwind-pay", posting(REQUIREMENTS))
    follow(client, "Northwind Pay", BOARD)
    prefs = client.get("/api/profile").json()["preferences"]
    weights = {k: 0 for k in ("experience", "education", "role", "location", "seniority")}
    save(client, preferences={**prefs, "match_weights": {"skills": 100, **weights}})
    assert only_job(client)["match"]["job_match_score"] == 71
    bad = {**prefs, "match_weights": {"skills": 90, **weights}}
    r = client.patch("/api/profile", json={"base_version": 3, "preferences": bad})
    assert r.status_code == 422 and "add up to 100" in r.text


def test_a_changed_profile_is_scored_again(client, ats):
    save(client, **PROFILE)
    ats.ashby("northwind-pay", posting(REQUIREMENTS))
    follow(client, "Northwind Pay", BOARD)
    before = only_job(client)["match"]
    skills = {"technical": ["Python", "PostgreSQL", "Kafka", "Docker"], "functional": []}
    save(client, skills=skills)
    after = only_job(client)["match"]
    assert after["job_match_score"] > before["job_match_score"]
    assert after["profile_version_no"] == before["profile_version_no"] + 1
    assert not after["outdated"]
    assert client.get("/api/jobs/summary").json()["unscored"] == 0


def test_a_good_score_never_hides_a_restriction(client, ats):
    save(client, **PROFILE)
    text = f"{REQUIREMENTS}<p>We are unable to sponsor visas for this role.</p>"
    ats.ashby("northwind-pay", posting(text, country="United Kingdom"))
    follow(client, "Northwind Pay", BOARD)
    job = only_job(client)
    match = job["match"]
    assert match["job_match_score"] >= 70
    assert match["category"] == match["eligibility_status"] == "not_eligible"
    assert match["visa_status"] == "unavailable"
    assert "not open to you" in match["recommendation"]
    assert job["evidence"][0]["quote"] == "We are unable to sponsor visas for this role."
    assert client.get("/api/jobs/summary").json()["strong_matches"] == 0
    assert client.get("/api/jobs", params={"eligibility": "eligible"}).json()["total"] == 0
    assert client.get("/api/jobs", params={"sponsorship": "unavailable"}).json()["total"] == 1
    assert client.get("/api/jobs", params={"min_score": 100}).json()["total"] == 0


@pytest.mark.parametrize(
    ("text", "country", "eligibility", "visa"),
    [
        ("We offer visa sponsorship.", "United Kingdom", "needs_sponsorship", "confirmed"),
        ("Great team and good coffee.", "United Kingdom", "needs_verification", "unverified"),
        ("You must have the right to work in the UK.", "United Kingdom", "not_eligible", None),
        ("You must have the right to work in Germany.", "Germany", "eligible", None),
        ("Must be a German citizen.", "Germany", "not_eligible", None),
        ("Must be a Croatian citizen.", "Germany", "needs_verification", None),
        ("An active security clearance is required.", "Germany", "needs_verification", None),
    ],
)
def test_eligibility(client, ats, text, country, eligibility, visa):
    save(client, **PROFILE)
    ats.ashby("northwind-pay", posting(f"{REQUIREMENTS}<p>{text}</p>", country=country))
    follow(client, "Northwind Pay", BOARD)
    match = only_job(client)["match"]
    assert match["eligibility_status"] == eligibility
    assert visa is None or match["visa_status"] == visa


def test_nothing_is_assumed_about_an_empty_profile(client, ats):
    ats.ashby("northwind-pay", ASHBY_JOB)
    follow(client, "Northwind Pay", BOARD)
    match = only_job(client)["match"]
    assert match["job_match_score"] is None
    assert match["eligibility_status"] == "needs_verification"
    assert "where you are allowed to work" in match["reasoning"]


UK_CSV = b"""\xef\xbb\xbfOrganisation Name,Town/City,County,Type & Rating,Route
 Northwind Pay Ltd,London,,Worker (A rating),Skilled Worker
Northwind Pay Ltd,London,,Worker (A rating),Scale-up
Lowrated Ltd,London,,Worker (B rating),Skilled Worker
Holy Ltd,London,,Worker (A rating),Religious Worker
Fernweh Foods Ltd t/a Harbor Eats,Leeds,,Worker (A rating),Skilled Worker
Lumen Partners UK Limited,York,,Worker (A rating),Skilled Worker
"""


def install_register(monkeypatch, raw: bytes = UK_CSV, minimum: int = 1) -> None:
    def load():
        return registers.parse_uk(raw), date(2026, 12, 24)

    source = registers.SOURCES["GB"]
    fake = registers.Source("GB", source.name, source.url, load, minimum)
    monkeypatch.setattr(registers, "SOURCES", {"GB": fake})
    enabled = get_settings().model_copy(update={"sponsor_registers_enabled": True})
    monkeypatch.setattr(registers, "get_settings", lambda: enabled)


def test_registered_employer_is_likely_but_never_confirmed(client, ats, monkeypatch):
    install_register(monkeypatch)
    save(client, **PROFILE)
    ats.ashby("northwind-pay", posting(REQUIREMENTS, country="United Kingdom"))
    company = follow(client, "Northwind Pay", BOARD)
    assert company["evidence"][0]["signal"] == "registered_sponsor"
    job = only_job(client)
    assert job["match"]["visa_status"] == "likely"
    assert job["match"]["eligibility_status"] == "needs_verification"
    evidence = job["evidence"][0]
    assert evidence["scope"] == "company" and evidence["source_date"] == "2026-12-24"
    assert evidence["quote"] == "Northwind Pay Ltd" and evidence["confidence"] == "medium"
    overview = client.get("/api/visa").json()
    assert overview["counts"] == {"confirmed": 0, "likely": 1, "unverified": 0, "unavailable": 0}
    assert overview["registers"][0]["entries"] == 3

    # What the posting says about itself is stronger than the register.
    text = f"{REQUIREMENTS}<p>We cannot sponsor visas for this position.</p>"
    ats.ashby("northwind-pay", posting(text, country="United Kingdom"))
    from tests.test_discovery import run

    run(client)
    assert only_job(client)["match"]["visa_status"] == "unavailable"


def test_register_names(client, monkeypatch):
    install_register(monkeypatch)
    registers.refresh_registers()
    with SessionLocal() as db:
        found = {
            n: [(x.exact, x.names) for x in registers.look_up(db, n)]
            for n in ("Harbor Eats", "Fernweh Foods", "Lumen", "Lowrated", "Holy", "North")
        }
    trade = [(True, ["Fernweh Foods Ltd t/a Harbor Eats"])]
    assert found["Harbor Eats"] == found["Fernweh Foods"] == trade
    assert found["Lumen"] == [(False, ["Lumen Partners UK Limited"])]  # similar, not proof
    assert found["Lowrated"] == found["Holy"] == found["North"] == []


def test_a_broken_register_download_keeps_the_old_one(client, monkeypatch):
    install_register(monkeypatch)
    registers.refresh_registers()
    with SessionLocal() as db:
        db.get_one(SponsorRegister, "GB").checked_at = None
        db.commit()
    install_register(monkeypatch, b"<html>maintenance</html>")
    registers.refresh_registers()
    with SessionLocal() as db:
        register = db.get_one(SponsorRegister, "GB")
        assert register.entries == 3 and register.last_error
        assert registers.look_up(db, "Northwind Pay")


def test_dutch_register():
    page = b"""<p>The overview was last updated on 1 December 2026.</p><table><thead><tr>
    <th>Organisation</th><th>KVK</th></tr></thead><tbody><tr><th scope="row">Windmill &amp; Co
    B.V.</th><td>1</td></tr></tbody></table>"""
    entries, published = registers.parse_nl(page)
    assert [e.name for e in entries] == ["Windmill & Co B.V."]
    assert published == date(2026, 12, 1)


@pytest.mark.parametrize(
    ("sentence", "signals"),
    [
        ("Visa sponsorship is available for this position.", ["offers"]),
        ("We can sponsor visas for the UK (not Spain)", ["offers"]),
        ("The company will not sponsor applicants for work visas.", ["refuses"]),
        ("Must be authorized to work without visa sponsorship.", ["refuses"]),
        ("We aren't able to sponsor visas for every role.", ["may_offer"]),
        ("Visa sponsorship is considered case by case.", ["may_offer"]),
        ("Will you require visa sponsorship now or in the future?", []),
        ("Provide executive-level technical sponsorship where needed.", []),
        ("Manage visa sponsorship for all our employees.", []),
        ("Evaluate conferences and sponsorship offers.", []),
        ("Security clearance is beneficial but not necessary.", []),
        ("We hire regardless of citizenship status.", []),
        ("We offer relocation assistance.", ["relocation"]),
    ],
)
def test_statements(sentence, signals):
    assert [s.signal for s in find_statements(sentence)] == signals


def test_classification_follows_the_evidence():
    def says(*signals, country=None):
        return [Statement(signal=s, quote="q", country=country) for s in signals]

    assert classify([], "GB", False)[0] == "unverified"
    assert classify([], "GB", True)[0] == "likely"
    assert classify(says("offers"), "GB", False)[0] == "confirmed"
    assert classify(says("offers", "may_offer"), "GB", True)[0] == "likely"
    assert classify(says("offers", "refuses"), "GB", True)[0] == "unverified"
    assert classify(says("offers", country="DE"), "GB", False)[0] == "unverified"


def test_skills_and_years():
    text = "Go to market with React.js, REST APIs and Go. The rest of the team uses R&D."
    assert find_skills(text) == ["React", "REST APIs", "Go"]
    assert mentions("We need underwater basket weaving", ["Underwater basket weaving"])
    assert not mentions("Javanese", ["Java"])
    jobs = [
        {"start_date": "Jan 2015", "end_date": "Dec 2018"},
        {"start_date": "06/2016", "end_date": "2019-12"},  # overlaps
    ]
    assert years_of_experience(ProfileDocument.model_validate({"experience": jobs})) == 5
    assert years_of_experience(ProfileDocument()) is None


@pytest.fixture
def fake_claude(monkeypatch):
    """Stands in for the Claude API. Only the network call is replaced."""
    calls, answers = [], {}

    def parse(**kwargs):
        calls.append(kwargs)
        answer = answers.get(kwargs["output_format"].__name__)
        stop = "end_turn" if answer else "refusal"
        return SimpleNamespace(stop_reason=stop, parsed_output=answer)

    fake = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(parse=parse)))
    monkeypatch.setattr(claude_api, "_client", lambda: fake)
    monkeypatch.setattr(claude_api, "is_configured", lambda: True)
    return SimpleNamespace(calls=calls, answers=answers)


def test_review_by_claude_is_checked(client, ats, fake_claude):
    save(client, **PROFILE)
    text = f"{REQUIREMENTS}<p>We cannot sponsor visas for this role.</p>"
    ats.ashby("northwind-pay", posting(text, country="United Kingdom"))
    follow(client, "Northwind Pay", BOARD)
    fake_claude.answers["_Reading"] = claude._Reading(
        required_skills=["Python", "Kafka", "COBOL"],
        preferred_skills=[],
        min_years=4,
        education_level="bachelor",
        education_text=None,
        education_flexible=False,
        level="senior",
        industry="Payments",
        statements=[claude._Statement(signal="offers", quote="We sponsor everyone!", country=None)],
    )
    fake_claude.answers["_Comparison"] = claude._Comparison(
        summary="You fit well.",
        matches=[
            claude._Match(requirement="Kafka", evidence="Built payment APIs in Python"),
            claude._Match(requirement="Python", evidence="Ten years at NASA"),
        ],
        gaps=["Docker"],
        questions=[],
    )
    job_id = only_job(client)["id"]
    assert client.post(f"/api/jobs/{job_id}/review").status_code == 202
    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["review_status"] == "done"
    assert [m["requirement"] for m in job["review"]["matches"]] == ["Kafka"]
    assert job["match"]["analyzed_by"] == "claude"
    assert job["match"]["missing_skills"] == []  # COBOL is not in the posting
    # An invented offer does not get in, and the refusal found by the rules stays.
    assert job["match"]["eligibility_status"] == "not_eligible"
    assert [e["signal"] for e in job["evidence"]] == ["refuses"]

    sent = json.dumps([c["messages"] for c in fake_claude.calls])
    assert "Built payment APIs" in sent
    for private in ("Ana Kovac", "ana@example.com", "nationality", "sponsorship_status"):
        assert private not in sent
    assert all("tools" not in c for c in fake_claude.calls)

    save(client, skills={"technical": ["Python"], "functional": []})
    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["review"]["outdated"] and "Kafka" in job["match"]["missing_skills"]


def test_review_failure_is_reported(client, ats, fake_claude):
    save(client, **PROFILE)
    ats.ashby("northwind-pay", posting(REQUIREMENTS))
    follow(client, "Northwind Pay", BOARD)
    job = only_job(client)
    assert job["match"]["job_match_score"] and job["match"]["analyzed_by"] == "rules"
    client.post(f"/api/jobs/{job['id']}/review")
    assert only_job(client)["review_status"] == "failed"


def test_review_needs_a_key(client, ats):
    save(client, **PROFILE)
    ats.ashby("northwind-pay", posting(REQUIREMENTS))
    follow(client, "Northwind Pay", BOARD)
    job = only_job(client)
    assert not job["review_available"]
    assert client.post(f"/api/jobs/{job['id']}/review").status_code == 409


def test_similar_meaning_counts(client, ats, monkeypatch):
    """The model itself is replaced: titles about servers are close to each other."""

    def embed(texts):
        out = np.zeros((len(texts), 384), dtype=np.float32)
        for i, t in enumerate(texts):
            out[i, 0 if "Backend" in t or "Site Reliability" in t else 1] = 1
        return out

    ats.ashby("northwind-pay", posting(REQUIREMENTS, title="Site Reliability Expert"))
    save(client, **PROFILE)
    follow(client, "Northwind Pay", BOARD)
    role = lambda: next(  # noqa: E731
        p for p in only_job(client)["match"]["parts"] if p["criterion"] == "role"
    )
    assert role()["score"] < 45
    monkeypatch.setattr(service, "embed", embed)
    with SessionLocal() as db:
        db.query(JobAnalysis).delete()
        db.commit()
    client.post("/api/jobs/score")
    assert role()["score"] == 100


def test_matches_are_private(new_user, ats):
    ats.ashby("northwind-pay", posting(REQUIREMENTS))
    ana, ben = new_user("ana@example.com"), new_user("ben@example.com")
    save(ana, **PROFILE)
    follow(ana, "Northwind Pay", BOARD)
    job_id = only_job(ana)["id"]
    assert ben.get(f"/api/jobs/{job_id}").status_code == 404
    assert ben.post(f"/api/jobs/{job_id}/review").status_code == 404
    follow(ben, "Northwind Pay", BOARD)
    assert only_job(ana)["match"]["job_match_score"]
    assert only_job(ben)["match"]["job_match_score"] is None
    with SessionLocal() as db:
        assert len(db.scalars(select(JobMatch)).all()) == 2
        raw = db.connection().exec_driver_sql("SELECT details FROM job_matches").all()
        assert not any(b"PostgreSQL" in bytes(r[0]) for r in raw)
