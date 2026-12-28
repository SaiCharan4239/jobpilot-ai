"""Scenario 6: a resume is tailored to one job, and used only after the user approves it."""

import io
import json
import zipfile
from datetime import timedelta
from types import SimpleNamespace

import pytest
from docx import Document
from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import ShortlistedJob
from app.schemas.resume import ResumeContent
from app.services.matching.analyze import Requirements
from app.services.resume.extract import PDF, extract
from app.services.tailoring import analysis, propose, service
from app.services.tailoring.checks import loses_modesty, new_words, problem_with
from tests.samples import pdf
from tests.test_discovery import BOARD, follow
from tests.test_matching import posting

TEXT = (
    "<h2>Requirements</h2><ul><li>Kafka and PostgreSQL</li><li>Terraform</li>"
    "<li>Global leadership of large teams</li></ul>"
)
CONTENT = {
    "full_name": "Ana Kovac",
    "headline": "Backend Engineer",
    "email": "ana@example.com",
    "phone": "+49 151 2345 6789",
    "summary": "Backend engineer working on payment systems.",
    "skills": ["Python", "SQL", "Postgres"],
    "experience": [
        {
            "company": "Northwind Pay",
            "title": "Backend Engineer",
            "start_date": "Mar 2021",
            "is_current": True,
            "highlights": [
                "Wrote the public API documentation",
                "Cut settlement latency by 40% by moving batch jobs to Kafka",
                "Helped to build the fraud checks",
            ],
        }
    ],
    "projects": [
        {"name": "Recipe box", "description": "A cooking site"},
        {"name": "Ledger", "description": "Double entry ledger", "technologies": ["PostgreSQL"]},
    ],
}


@pytest.fixture
def job(client, ats) -> dict:
    """A user with a reviewed main resume (version 2), and one job."""
    ats.ashby("northwind-pay", posting(TEXT))
    follow(client, "Northwind Pay", BOARD)
    rid = client.post("/api/resumes", files={"file": ("cv.pdf", pdf())}).json()["id"]
    r = client.put(f"/api/resumes/{rid}/content", json={"base_version": 1, "content": CONTENT})
    assert r.is_success, r.text
    found = client.get("/api/jobs").json()["items"][0]
    return {"id": found["id"], "url": f"/api/jobs/{found['id']}/resume", "resume": rid}


def choose(client, job: dict, choice: str, **extra) -> dict:
    r = client.put(job["url"], json={"choice": choice, **extra})
    assert r.is_success, r.text
    return client.get(job["url"]).json()


def approve(client, job: dict, revision: int):
    return client.post(f"{job['url']}/approve", json={"revision": revision})


def claude_says(monkeypatch, **suggestions) -> list[dict]:
    calls: list[dict] = []

    def fake(_system, data, output):
        calls.append(data)
        return output.model_validate(
            {"summary": None, "bullets": [], "recommendations": [], **suggestions}
        )

    monkeypatch.setattr(
        propose,
        "claude",
        SimpleNamespace(
            is_configured=lambda: True, structured=fake, ClaudeError=propose.claude.ClaudeError
        ),
    )
    return calls


def test_tailored_resume_needs_approval(client, job):
    assert client.get(job["url"]).json()["status"] is None
    state = choose(client, job, "tailor")
    assert state["status"] == "review" and state["approved"] is None
    assert state["base"]["version_no"] == 2
    changes = {c["id"]: c for c in state["proposal"]["changes"]}
    # Kafka is not listed, but the experience shows it. Terraform appears nowhere.
    assert changes["skills"]["after"] == ["Postgres", "Kafka", "Python", "SQL"]
    assert changes["bullet_order-0"]["after"][0].startswith("Cut settlement latency")
    assert changes["project_order"]["after"] == ["Ledger", "Recipe box"]
    assert state["proposal"]["keywords"]["missing"] == ["Terraform"]
    assert state["preview"]["skills"][0] == "Postgres"
    assert len(client.get("/api/resumes").json()) == 1  # nothing is stored yet

    draft = client.get(f"{job['url']}/draft")
    assert "Ledger" in extract(draft.content, PDF).text

    assert approve(client, job, state["revision"] - 1).status_code == 409
    done = approve(client, job, state["revision"]).json()
    assert done["status"] == "approved" and done["approved"]["tailored"]
    tailored = client.get(f"/api/resumes/{done['approved']['resume_id']}").json()
    assert tailored["job_id"] == job["id"] and not tailored["is_primary"]
    assert tailored["based_on"] == {
        "resume_id": job["resume"],
        "title": "cv",
        "version_no": 2,
    }
    version = client.get(f"/api/resumes/{tailored['id']}/versions/1").json()
    assert version["source"] == "tailored" and version["content"] == state["preview"]
    file = client.get(
        f"/api/resumes/{tailored['id']}/versions/1/download", params={"format": "docx"}
    )
    assert any("Kafka" in p.text for p in Document(io.BytesIO(file.content)).paragraphs)
    # The original is as it was.
    original = client.get(f"/api/resumes/{job['resume']}/versions/2").json()["content"]
    assert original["skills"] == CONTENT["skills"]


def test_changes_are_decided_one_by_one(client, job):
    state = choose(client, job, "preview")
    assert {c["decision"] for c in state["proposal"]["changes"]} == {"undecided"}
    assert state["preview"]["skills"] == CONTENT["skills"]
    assert approve(client, job, state["revision"]).json()["detail"]["code"] == "undecided"
    decisions = [
        {"id": c["id"], "decision": "accepted" if c["id"] == "skills" else "rejected"}
        for c in state["proposal"]["changes"]
    ]
    body = {"revision": state["revision"], "changes": decisions}
    after = client.patch(job["url"], json=body).json()
    assert client.patch(job["url"], json=body).status_code == 409  # shown state is out of date
    assert after["preview"]["skills"][0] == "Postgres"
    assert after["preview"]["projects"][0]["name"] == "Recipe box"
    assert approve(client, job, after["revision"]).json()["status"] == "approved"


def test_existing_resume_is_pinned(client, job):
    state = choose(client, job, "existing")
    assert state["status"] == "approved"
    assert state["approved"] == {
        "resume_id": job["resume"],
        "title": "cv",
        "version_no": 2,
        "tailored": False,
    }
    edited = {**CONTENT, "headline": "Engineer"}
    client.put(f"/api/resumes/{job['resume']}/content", json={"base_version": 2, "content": edited})
    state = client.get(job["url"]).json()
    assert state["approved"]["version_no"] == 2 and state["newer_version_no"] == 3
    r = client.post(f"{job['url']}/approve-version", json={"version_no": 3})
    assert r.json()["approved"]["version_no"] == 3 and r.json()["newer_version_no"] is None
    assert client.post(f"{job['url']}/approve-version", json={"version_no": 9}).status_code == 404


def test_only_safe_texts_of_claude_are_shown(client, job, monkeypatch):
    calls = claude_says(
        monkeypatch,
        summary={"text": "Backend engineer for payment systems with Kafka.", "reason": "Fits."},
        bullets=[
            {
                "job": 0,
                "point": 1,
                "text": "Reduced settlement latency by 40% using Kafka",
                "reason": "Clearer.",
            },
            {"job": 0, "point": 2, "text": "Built the fraud checks", "reason": "Shorter."},
            {"job": 0, "point": 0, "text": "Wrote API documentation in Terraform", "reason": ""},
            {"job": 7, "point": 0, "text": "Not there", "reason": ""},
        ],
        recommendations=["How many people used the API?"],
    )
    proposal = choose(client, job, "tailor")["proposal"]
    texts = {
        c["id"]: c["after"][0] for c in proposal["changes"] if c["kind"] in ("summary", "bullet")
    }
    assert texts == {
        "summary": "Backend engineer for payment systems with Kafka.",
        "bullet-0-1": "Reduced settlement latency by 40% using Kafka",
    }
    assert proposal["dropped"] == 2 and proposal["method"] == "claude"
    sent = json.dumps(calls[0])
    assert "Kovac" not in sent and "ana@example.com" not in sent and "+49" not in sent


def test_rewritten_points_keep_their_place_when_reordered(client, job, monkeypatch):
    claude_says(
        monkeypatch,
        bullets=[
            {
                "job": 0,
                "point": 1,
                "text": "Reduced settlement latency by 40% using Kafka",
                "reason": "Clearer.",
            }
        ],
    )
    preview = choose(client, job, "tailor")["preview"]
    assert preview["experience"][0]["highlights"] == [
        "Reduced settlement latency by 40% using Kafka",
        "Wrote the public API documentation",
        "Helped to build the fraud checks",
    ]


def test_own_wording_is_kept_and_checked(client, job, monkeypatch):
    claude_says(monkeypatch, summary={"text": "Engineer for payment systems.", "reason": "Short."})
    state = choose(client, job, "preview")
    change = {"id": "summary", "decision": "accepted", "text": "Payment engineer. Knows Terraform."}
    body = {"revision": state["revision"], "changes": [change]}
    state = client.patch(job["url"], json=body).json()
    shown = next(c for c in state["proposal"]["changes"] if c["id"] == "summary")
    assert shown["edited"] and shown["not_in_resume"] == ["Knows", "Terraform"]
    assert state["preview"]["summary"] == change["text"]
    body = {"revision": state["revision"], "changes": [{**change, "id": "skills"}]}
    assert client.patch(job["url"], json=body).status_code == 422


def test_without_claude_the_order_is_still_suggested(client, job, monkeypatch):
    def fail(*_):
        raise propose.claude.ClaudeError("down")

    monkeypatch.setattr(propose.claude, "is_configured", lambda: True)
    monkeypatch.setattr(propose.claude, "structured", fail)
    proposal = choose(client, job, "tailor")["proposal"]
    assert proposal["method"] == "rules" and "could not be reached" in proposal["warning"]
    assert {c["kind"] for c in proposal["changes"]} == {"skills", "bullet_order", "project_order"}


def test_tailoring_again_adds_a_version(client, job):
    first = approve(client, job, choose(client, job, "tailor")["revision"]).json()["approved"]
    state = choose(client, job, "tailor")
    assert state["approved"] is None  # the old approval does not cover the new draft
    second = approve(client, job, state["revision"]).json()["approved"]
    assert second["resume_id"] == first["resume_id"] and second["version_no"] == 2


def test_tailored_resumes_stay_apart(client, job):
    done = approve(client, job, choose(client, job, "tailor")["revision"]).json()["approved"]
    url = f"/api/resumes/{done['resume_id']}"
    assert client.patch(url, json={"is_primary": True}).status_code == 409
    assert client.post(f"{url}/file", files={"file": ("cv.pdf", pdf())}).status_code == 409
    r = client.put(job["url"], json={"choice": "existing", "resume_id": done["resume_id"]})
    assert r.status_code == 409
    # The original can go without taking the approved copy along, and the copy never leads.
    assert client.delete(f"/api/resumes/{job['resume']}").status_code == 204
    assert [r["is_primary"] for r in client.get("/api/resumes").json()] == [False]
    assert client.get(job["url"]).json()["status"] == "approved"
    # Without the copy, the job needs a new choice.
    assert client.delete(url).status_code == 204
    state = client.get(job["url"]).json()
    assert state["status"] == "choose" and state["approved"] is None
    assert client.put(job["url"], json={"choice": "tailor"}).json()["detail"]["code"] == "no_resume"


def test_deleting_the_original_ends_a_review(client, job):
    revision = choose(client, job, "tailor")["revision"]
    client.delete(f"/api/resumes/{job['resume']}")
    assert client.get(job["url"]).json()["status"] == "choose"
    assert approve(client, job, revision).status_code == 409


def test_shortlist(client, job):
    url = f"/api/jobs/{job['id']}/shortlist"
    assert client.get("/api/shortlist").json() == []
    assert client.put(url).status_code == client.put(url).status_code == 204
    assert client.get("/api/shortlist").json()[0]["status"] == "choose"
    page = client.get("/api/jobs", params={"shortlisted": True}).json()
    assert page["items"][0]["resume_status"] == "choose"
    assert client.get(f"/api/jobs/{job['id']}").json()["resume_status"] == "choose"
    assert client.delete(url).status_code == 204
    assert client.get("/api/jobs", params={"shortlisted": True}).json()["total"] == 0


def test_a_lost_proposal_can_be_asked_for_again(client, job, monkeypatch):
    monkeypatch.setattr(service, "make_proposal", lambda *_: None)
    assert choose(client, job, "tailor")["status"] == "pending"
    with SessionLocal() as db:
        db.scalars(select(ShortlistedJob)).one().requested_at -= timedelta(minutes=11)
        db.commit()
    assert client.get(job["url"]).json()["status"] == "failed"
    monkeypatch.undo()


def test_other_users_cannot_reach_it(client, job, new_user):
    revision = choose(client, job, "tailor")["revision"]
    ben = new_user("ben@example.com")
    for follows in (False, True):
        if follows:
            follow(ben, "Northwind Pay", BOARD)
            assert ben.get(job["url"]).json()["status"] is None
            assert ben.get("/api/shortlist").json() == []
            assert approve(ben, job, revision).status_code == 409
            body = {"choice": "existing", "resume_id": job["resume"]}
            assert ben.put(job["url"], json=body).status_code == 404
        else:
            assert ben.get(job["url"]).status_code == 404
            assert approve(ben, job, revision).status_code == 404
            assert ben.get(f"{job['url']}/draft").status_code == 404
            assert ben.put(f"/api/jobs/{job['id']}/shortlist").status_code == 404
    assert client.get(job["url"]).json()["status"] == "review"


def test_export_contains_suggestions(client, job):
    choose(client, job, "tailor")
    data = client.get("/api/account/export").content
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        saved = json.loads(z.read("data.json"))["shortlist"]
    assert saved[0]["status"] == "review" and saved[0]["suggestions"]["changes"]


SOURCE = "Cut settlement latency by 40% by moving batch jobs to Postgres in a team of 5"
POSTING = "Scale distributed systems. Own the roadmap. Stakeholder communication, Terraform."


@pytest.mark.parametrize(
    "text",
    [
        "Reduced settlement latency by 40% by moving batch jobs to PostgreSQL",
        "Moved batch jobs to Postgres in a team of 5, cutting settlement latency by 40%",
        "Lowered settlement latency by 40% using Postgres",
    ],
)
def test_safe_rewrites(text):
    assert problem_with(text, SOURCE, POSTING) is None


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("Cut settlement latency by 60%", "new number"),
        ("Cut settlement latency by 5%", "new number"),
        ("Cut settlement latency by forty percent", "stronger claim"),
        ("Cut settlement latency by 40% with Kafka", "new skill"),
        ("Led a team of 5", "stronger claim"),
        ("Significantly cut settlement latency", "stronger claim"),
        ("Cut settlement latency by 40% at Fabrikam", "new name"),
        ("Cut settlement latency in distributed jobs", "taken from the posting"),
        ("Cut latency through stakeholder jobs", "taken from the posting"),
        ("Cut latency and delighted merchants", "not in the resume"),
        ("Moved and scaled batch jobs", "taken from the posting"),
        ("Designed batch jobs", "not in the resume"),
        ("Improved settlement by moving batch jobs", "not in the resume"),
    ],
)
def test_rewrites_that_claim_more_are_refused(text, why):
    assert (problem_with(text, SOURCE, POSTING) or "").startswith(why)


def test_modest_wording_stays():
    assert loses_modesty("Built the fraud checks", "Helped to build the fraud checks")
    assert not loses_modesty("Assisted in building checks", "Helped to build the fraud checks")
    assert loses_modesty("Used Kafka", "Basic use of Kafka")


def test_new_words():
    assert new_words("Knows Terraform and SQL", "SQL") == ["Knows", "Terraform"]


def test_analysis():
    content = ResumeContent.model_validate(CONTENT)
    need = Requirements(required_skills=["PostgreSQL", "Terraform"], preferred_skills=["Docker"])
    keywords = analysis.compare_keywords(content, need, ["docker"])
    assert keywords.in_resume == ["PostgreSQL"]
    assert keywords.only_in_profile == ["Docker"] and keywords.missing == ["Terraform"]
    assert analysis.format_notes(content) == []
    bare = ResumeContent.model_validate(
        {"experience": [{"company": "Acme", "highlights": ["I did things"]}]}
    )
    notes = " ".join(n.text for n in analysis.format_notes(bare))
    for expected in ("name", "email or phone", "skills section", "date missing: Acme", '"I"'):
        assert expected in notes
    assert analysis.has_result("used by 300 merchants for $2 million")
    assert analysis.has_result("Served 300 customers") and not analysis.has_result("Since 2021")


def test_skill_groups_stay_together():
    content = ResumeContent(
        skill_groups=[
            {"name": "Cloud", "skills": ["Linux", "AWS (Lambda, S3)", "Docker"]},
            {"name": "Languages", "skills": ["Java", "Python"]},
        ],
        experience=[
            {"title": "Engineer", "company": "Acme", "highlights": ["Moved jobs to Kafka"]}
        ],
    )
    need = Requirements(required_skills=["AWS", "Python", "Kafka"], preferred_skills=["Docker"])
    [change] = propose._ordering(content, SimpleNamespace(title="", description=""), need)
    assert change.kind == "skills" and "Adds Kafka" in change.reason
    after = propose.apply(content, [change])
    assert [g.name for g in after.skill_groups] == ["Cloud", "Languages"]
    cloud, languages = (g.skills for g in after.skill_groups)
    assert [s for s in cloud if s != "Kafka"] == ["AWS (Lambda, S3)", "Docker", "Linux"]
    assert [s for s in languages if s != "Kafka"] == ["Python", "Java"]
    assert after.skills == [*cloud, *languages] and after.skills.count("Kafka") == 1
