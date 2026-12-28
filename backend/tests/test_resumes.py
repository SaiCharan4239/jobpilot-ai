import io

import pdfplumber
from docx import Document

from app.services.storage import get_store
from tests.samples import docx, pdf


def upload(client, data=None, name="cv.pdf", path="/api/resumes", **form):
    return client.post(path, files={"file": (name, data or pdf())}, data=form)


def content_of(client, resume_id, version=1):
    return client.get(f"/api/resumes/{resume_id}/versions/{version}").json()


def check_parsed(content):
    assert content["full_name"] == "Ana Kovac"
    assert content["email"] == "ana@example.com"
    assert content["phone"] == "+49 151 2345 6789"
    assert content["links"] == ["https://linkedin.com/in/anakovac"]
    first, second = content["experience"]
    assert (first["company"], first["title"]) == ("Northwind Pay", "Senior Backend Engineer")
    assert (first["start_date"], first["is_current"]) == ("Mar 2021", True)
    assert len(first["highlights"]) == 2
    assert (second["company"], second["end_date"]) == ("Fabrikam GmbH", "02/2021")
    assert content["education"][0]["institution"] == "University of Zagreb"
    assert {"Python", "Go", "SQL", "Kafka", "C++"} <= set(content["skills"])
    assert content["certifications"][0]["name"] == "AWS Certified Developer"


def test_pdf_and_docx_are_parsed(client):
    for name, data in (("cv.pdf", pdf()), ("cv.docx", docx())):
        r = upload(client, data, name)
        assert r.status_code == 201, r.text
        body = content_of(client, r.json()["id"])
        assert (body["parse_status"], body["parser"]) == ("done", "basic"), body
        check_parsed(body["content"])


def test_original_file_is_preserved_through_edits_and_replacement(client):
    original = pdf()
    rid = upload(client, original).json()["id"]
    content = content_of(client, rid)["content"]
    content["headline"] = "Staff Engineer"
    r = client.put(f"/api/resumes/{rid}/content", json={"base_version": 1, "content": content})
    assert r.status_code == 200, r.text
    assert upload(client, docx(), "new.docx", f"/api/resumes/{rid}/file").status_code == 201

    versions = client.get(f"/api/resumes/{rid}").json()["versions"]
    assert [(v["version_no"], v["source"]) for v in versions] == [
        (3, "upload"),
        (2, "edit"),
        (1, "upload"),
    ]
    r = client.get(f"/api/resumes/{rid}/versions/1/download")
    assert r.content == original
    assert content_of(client, rid, 1)["content"]["headline"] == "Senior Backend Engineer"
    assert content_of(client, rid, 2)["content"]["headline"] == "Staff Engineer"


def test_stale_edit_is_refused(client):
    rid = upload(client).json()["id"]
    body = {"base_version": 1, "content": content_of(client, rid)["content"]}
    body["content"]["headline"] = "A"
    assert client.put(f"/api/resumes/{rid}/content", json=body).status_code == 200
    body["content"]["headline"] = "B"
    assert client.put(f"/api/resumes/{rid}/content", json=body).status_code == 409


def test_generated_downloads_contain_the_content(client):
    rid = upload(client).json()["id"]
    content = content_of(client, rid)["content"]
    content["full_name"] = "Łukasz <Żak> & Co"
    client.put(f"/api/resumes/{rid}/content", json={"base_version": 1, "content": content})
    url = f"/api/resumes/{rid}/versions/2/download"

    made = client.get(url, params={"format": "pdf"})
    with pdfplumber.open(io.BytesIO(made.content)) as doc:
        text = "\n".join(p.extract_text() for p in doc.pages)
    assert "Łukasz <Żak> & Co" in text and "Northwind Pay" in text

    made = client.get(url, params={"format": "docx"})
    text = "\n".join(p.text for p in Document(io.BytesIO(made.content)).paragraphs)
    assert "Łukasz <Żak> & Co" in text and "Fabrikam GmbH" in text


def test_primary_resume_moves(client):
    a, b = (upload(client, title=t).json() for t in "AB")
    assert (a["is_primary"], b["is_primary"]) == (True, False)
    client.patch(f"/api/resumes/{b['id']}", json={"is_primary": True})
    listed = client.get("/api/resumes").json()
    assert [(r["title"], r["is_primary"]) for r in listed] == [("B", True), ("A", False)]
    assert client.delete(f"/api/resumes/{b['id']}").status_code == 204
    assert [r["is_primary"] for r in client.get("/api/resumes").json()] == [True]


def test_delete_removes_the_stored_file(client):
    rid = upload(client).json()["id"]
    root = get_store().backend.root
    files = [f for f in root.rglob("*") if f.is_file()]
    assert files and all(b"%PDF" not in f.read_bytes() for f in files)  # encrypted
    client.delete(f"/api/resumes/{rid}")
    assert not any(f.is_file() for f in root.rglob("*"))
    assert client.get(f"/api/resumes/{rid}").status_code == 404


def test_unreadable_files(client):
    assert upload(client, b"MZ not a resume", "cv.pdf").status_code == 415
    assert upload(client, b"x" * (5 * 1024 * 1024 + 1)).status_code == 413
    for data in (b"%PDF-1.7 broken", pdf([""])):  # damaged, and no text
        r = upload(client, data)
        assert r.status_code == 201
        body = content_of(client, r.json()["id"])
        assert body["parse_status"] == "failed" and body["parse_error"]
        # The file itself is still there
        rid = r.json()["id"]
        assert client.get(f"/api/resumes/{rid}/versions/1/download").content == data
        assert client.post(f"/api/resumes/{rid}/versions/1/parse").status_code == 202


def test_apply_to_profile_only_touches_chosen_sections(client):
    client.patch(
        "/api/profile",
        json={"base_version": 1, "personal": {"nationality": "HR", "location": "Split"}},
    )
    rid = upload(client).json()["id"]
    found = client.get(f"/api/resumes/{rid}/versions/1/profile-changes").json()
    chosen = [c["id"] for c in found["changes"] if c["section"] in ("personal", "skills")]
    path = f"/api/resumes/{rid}/versions/1/apply-to-profile"
    stale = client.post(path, json={"profile_version": 1, "changes": chosen})
    assert stale.status_code == 409
    r = client.post(path, json={"profile_version": found["profile_version"], "changes": chosen})
    profile = r.json()["profile"]
    assert profile["personal"]["full_name"] == "Ana Kovac"
    assert profile["personal"]["linkedin_url"] == "https://linkedin.com/in/anakovac"
    # Not in the resume, so left alone
    assert (profile["personal"]["nationality"], profile["personal"]["location"]) == ("HR", "Split")
    assert "Kafka" in profile["skills"]["technical"]
    assert profile["experience"] == []
