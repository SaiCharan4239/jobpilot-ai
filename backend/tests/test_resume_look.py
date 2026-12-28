"""A document made from a resume looks like the uploaded one, and a new reading keeps edits."""

import io

import pdfplumber
import pytest
from docx import Document
from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import ResumeVersion
from app.schemas.resume import ResumeContent
from app.services.resume import compare, parser
from app.services.resume.extract import DOCX, PDF
from app.services.resume.render import to_docx, to_pdf
from tests.samples import DUTIES, GROUPS, compact_pdf, designed_pdf, docx, pdf


def read(data: bytes, kind: str = PDF) -> ResumeContent:
    return parser.parse_resume(data, kind).content


def test_reads_groups_team_field_grade_and_unusual_sections():
    c = read(compact_pdf())
    assert {g.name: g.skills for g in c.skill_groups} == GROUPS
    assert c.skills == [s for skills in GROUPS.values() for s in skills]
    first = c.experience[0]
    assert (first.company, first.title, first.team) == (
        "Alpenfrucht",
        "Logistics Manager (Fresh Food / Export)",
        "Cold Chain Programme (Retail)",
    )
    assert first.highlights[:3] == [f"{k}: {v}." for k, v in DUTIES.items()]
    [school] = c.education
    assert (school.degree, school.specialization) == ("BSc", "Business Logistics")
    assert (school.institution, school.grade) == ("Steyr College, Steyr", "GPA: 3.6/4.0")
    assert school.achievements == []
    assert c.achievements == ["Depot of the Year (2022); Safety Award (2019)."]
    assert c.extra_sections[0].title == "COMMUNITY WORK"
    assert c.extra_sections[0].items == ["Drives the van of the local food bank on Saturdays"]
    assert c.location == "Graz, Austria"


HEADINGS = [
    "PROFESSIONAL SUMMARY",
    "PROFESSIONAL EXPERIENCE",
    "TECHNICAL SKILLS",
    "EDUCATION",
    "AWARDS & RECOGNITION",
    "COMMUNITY WORK",
]


@pytest.mark.parametrize("serif", [False, True])
def test_document_looks_like_the_upload(serif):
    source = compact_pdf(18, serif)
    c = read(source)
    made = to_pdf(c)
    with pdfplumber.open(io.BytesIO(source)) as a, pdfplumber.open(io.BytesIO(made)) as b:
        assert len(a.pages) == len(b.pages) == 1
        page = b.pages[0]
        lines = page.extract_text_lines()
        texts = [line["text"] for line in lines]
        assert [t for t in texts if t in HEADINGS] == HEADINGS
        name = lines[0]
        assert abs((name["x0"] + name["x1"]) / 2 - page.width / 2) < 3
        assert "Alpenfrucht | Logistics Manager (Fresh Food / Export) | Mar 2020 – Present" in texts
        assert len([r for r in page.lines if r["x1"] - r["x0"] > 400]) == len(HEADINGS)
        bold = "".join(ch["text"] for ch in page.chars if "Bold" in ch["fontname"])
        for word in ("Delivery planning:", "fleet operations", "Data:", "BSc, Business Logistics"):
            assert word.replace(" ", "") in bold.replace(" ", "")
        assert "late deliveries" not in bold
        serifs = {"Serif" in ch["fontname"] or "Times" in ch["fontname"] for ch in page.chars}
        assert serifs == {serif}
    # Reading the made document gives the same content again.
    again = read(made)
    assert again.model_dump(exclude={"style"}) == c.model_dump(exclude={"style"})


def test_longer_text_still_fits_the_page_of_the_upload():
    c = read(compact_pdf(18))
    c.experience[0].highlights += c.experience[0].highlights[:5]
    with pdfplumber.open(io.BytesIO(to_pdf(c))) as made:
        assert len(made.pages) == 1
        assert min(ch["size"] for ch in made.pages[0].chars) >= 8
    # Far too much text goes on a second page, and stays readable.
    c.experience[0].highlights *= 3
    with pdfplumber.open(io.BytesIO(to_pdf(c))) as made:
        assert len(made.pages) > 1
        assert min(ch["size"] for ch in made.pages[0].chars) >= 9


def test_word_document_has_the_same_look():
    c = read(compact_pdf())
    data = to_docx(c)
    doc = Document(io.BytesIO(data))
    assert [p.text for p in doc.paragraphs if p.style.name == "Heading 1"] == HEADINGS
    again = read(data, DOCX)
    same = {"style", "links"}
    assert again.model_dump(exclude=same) == c.model_dump(exclude=same)
    assert again.style and again.style.centered and again.style.rules and again.style.bold_labels


@pytest.mark.parametrize("data", [pdf(), designed_pdf()])
def test_other_layouts_can_be_rendered_and_read_again(data):
    c = read(data)
    again = read(to_pdf(c))
    for key in ("full_name", "summary", "skills", "achievements"):
        assert getattr(again, key) == getattr(c, key)
    assert [e.highlights for e in again.experience] == [e.highlights for e in c.experience]
    assert [(e.title, e.company) for e in again.experience] == [
        (e.title, e.company) for e in c.experience
    ]
    assert read(to_docx(c), DOCX).full_name == c.full_name


def test_plain_word_file_and_empty_content():
    assert read(docx(), DOCX).style is not None
    assert to_pdf(ResumeContent()).startswith(b"%PDF")
    assert to_docx(ResumeContent(full_name="Łukasz Żak 李雷"))


def as_read_before(content: dict) -> dict:
    """What the first version of the reader made of `compact_pdf`."""
    old = {k: v for k, v in content.items() if k not in ("style", "skill_groups", "extra_sections")}
    jobs = [{k: v for k, v in e.items() if k != "team"} for e in content["experience"]]
    broken = ["(cid:127) Delivery planning: Planned the routes of 40 vans", "in three cities"]
    jobs[0] |= {"title": "Logistics Manager (Fresh Food / Export", "highlights": broken}
    school = content["education"][0] | {"specialization": None, "grade": None}
    school |= {"institution": "Steyr College", "achievements": ["AWARDS & RECOGNITION"]}
    skills = ["Route", "planning", "fleet management", "SAP (MM", "SD", "WM)", "Excel", "SQL"]
    return old | {
        "experience": jobs,
        "education": [school],
        "skills": skills,
        "location": None,
        "achievements": [],
    }


def upload_old(client) -> tuple[str, dict]:
    files = {"file": ("cv.pdf", compact_pdf(), PDF)}
    rid = client.post("/api/resumes", files=files).json()["id"]
    content = client.get(f"/api/resumes/{rid}/versions/1").json()["content"]
    with SessionLocal() as db:
        version = db.scalars(select(ResumeVersion).where(ResumeVersion.resume_id == rid)).one()
        version.content = as_read_before(content)
        db.commit()
    return rid, content


def test_reading_again_corrects_the_resume_and_keeps_edits(client):
    rid, right = upload_old(client)
    base = f"/api/resumes/{rid}"
    assert client.get(base).json()["outdated"]
    mine = client.get(f"{base}/versions/1").json()["content"]
    mine["location"] = "Graz, Styria"
    mine["experience"][0]["location"] = "Graz"
    mine["skills"] += ["Go"]
    mine["experience"][0]["highlights"] += ["Trained two apprentices"]
    r = client.put(f"{base}/content", json={"base_version": 1, "content": mine})
    assert r.json()["latest"]["version_no"] == 2

    assert client.post(f"{base}/read-again").status_code == 201
    after = client.get(base).json()
    assert not after["outdated"]
    assert [v["source"] for v in after["versions"]] == ["edit", "upload", "edit", "upload"]
    assert client.get(f"{base}/versions/3").json()["content"] == right
    latest = client.get(f"{base}/versions/4").json()
    content = latest["content"]
    assert content["location"] == "Graz, Styria"
    job, read_job = content["experience"][0], right["experience"][0]
    assert (job["title"], job["location"]) == (read_job["title"], "Graz")
    assert job["highlights"] == [*read_job["highlights"], "Trained two apprentices"]
    assert content["skills"] == [*right["skills"], "Go"]
    assert content["skill_groups"][-1] == {"name": None, "skills": ["Go"]}
    assert content["education"] == right["education"]
    assert content["style"] == right["style"]
    assert any("Graz, Styria" in w and "Graz, Austria" in w for w in latest["warnings"])

    # Once more: nothing is lost, and nothing is added twice.
    client.post(f"{base}/read-again")
    versions = client.get(base).json()["versions"]
    assert client.get(f"{base}/versions/{versions[0]['version_no']}").json()["content"] == content


def test_another_file_is_taken_as_it_is(client):
    rid, _ = upload_old(client)
    base = f"/api/resumes/{rid}"
    mine = client.get(f"{base}/versions/1").json()["content"] | {"location": "Linz"}
    client.put(f"{base}/content", json={"base_version": 1, "content": mine})
    client.post(f"{base}/file", files={"file": ("new.pdf", pdf(), PDF)})
    after = client.get(base).json()
    assert after["latest"]["source"] == "upload" and after["latest"]["version_no"] == 3


def test_profile_is_corrected_without_losing_what_was_typed(client):
    rid, right = upload_old(client)
    base = f"/api/resumes/{rid}"

    def changes(version: int) -> dict:
        return client.get(f"{base}/versions/{version}/profile-changes").json()

    def take(version: int, found: dict, ids: list[str]) -> dict:
        body = {"profile_version": found["profile_version"], "changes": ids}
        r = client.post(f"{base}/versions/{version}/apply-to-profile", json=body)
        assert r.status_code == 200, r.text
        return r.json()

    found = changes(1)
    state = take(1, found, [c["id"] for c in found["changes"]])
    assert changes(1)["changes"] == []
    profile = state["profile"]
    assert "Route" in profile["skills"]["technical"]
    profile["personal"] |= {"location": "Graz, Styria", "headline": "Head of Logistics"}
    profile["experience"][0]["location"] = "Graz"
    profile["experience"].append({"company": "Family Farm", "title": "Helper"})
    profile["skills"]["technical"] += ["Go"]
    state = client.patch(
        "/api/profile",
        json={
            "base_version": state["version_no"],
            **{k: profile[k] for k in ("personal", "experience", "skills")},
        },
    ).json()

    client.post(f"{base}/read-again")
    found = changes(2)
    by_id = {c["id"]: c for c in found["changes"]}
    for key in ("personal.location", "personal.headline"):
        assert by_id[key]["yours"] and not by_id[key]["suggested"]
    assert by_id["skills"]["kept"] == ["Go"]
    assert not any("Family Farm" in " ".join(c["before"]) for c in found["changes"])
    after = take(2, found, [c["id"] for c in found["changes"] if c["suggested"]])["profile"]
    assert after["personal"]["location"] == "Graz, Styria"
    assert after["personal"]["headline"] == "Head of Logistics"
    assert after["skills"]["technical"] == [*right["skills"], "Go"]
    first = after["experience"][0]
    assert first["title"] == right["experience"][0]["title"]
    assert first["highlights"] == right["experience"][0]["highlights"]
    assert (first["location"], first["team"]) == ("Graz", "Cold Chain Programme (Retail)")
    assert after["experience"][-1]["company"] == "Family Farm"
    assert after["education"] == right["education"]
    left = changes(2)["changes"]
    assert {c["id"] for c in left} == {"personal.location", "personal.headline"}


def test_lists_keep_additions_and_removals():
    new = ["log analysis", "SQL", "JavaScript", "Docker"]
    old = ["log", "analysis", "SQL", "JavaScript", "Docker"]
    mine = ["log", "analysis", "SQL", "JavaScript", "Java"]  # removed Docker, added Java
    assert compare._merge(mine, new, [["other"], old]) == (
        ["log analysis", "SQL", "JavaScript", "Java"],
        ["Java"],
    )
    assert compare._merge([], new, [old]) == (new, [])
