"""Scenario 10: two users never see or change each other's data."""

import io
import json
import zipfile

from fastapi.testclient import TestClient

from app.main import app
from app.services.storage import get_store
from tests.conftest import PASSWORD
from tests.samples import pdf


def test_users_are_isolated(new_user):
    ana, ben = new_user("ana@example.com"), new_user("ben@example.com")
    ana.patch(
        "/api/profile",
        json={
            "base_version": 1,
            "personal": {"full_name": "Ana Kovac"},
            "preferences": {"target_roles": ["Chef"]},
        },
    )
    rid = ana.post("/api/resumes", files={"file": ("cv.pdf", pdf())}).json()["id"]
    before = ana.get(f"/api/resumes/{rid}").json()
    session = ana.get("/api/auth/sessions").json()[0]["id"]

    mine = ben.get("/api/profile").json()
    assert mine["profile"]["personal"]["full_name"] is None
    assert mine["preferences"]["target_roles"] == []
    assert ben.get("/api/profile/versions/2").status_code == 404
    assert ben.get("/api/resumes").json() == []

    base = f"/api/resumes/{rid}"
    content = ana.get(f"{base}/versions/1").json()["content"]
    attempts = [
        ben.get(base),
        ben.patch(base, json={"title": "stolen"}),
        ben.patch(base, json={"is_primary": True}),
        ben.delete(base),
        ben.post(f"{base}/file", files={"file": ("cv.pdf", pdf())}),
        ben.put(f"{base}/content", json={"base_version": 1, "content": content}),
        ben.get(f"{base}/versions/1"),
        ben.post(f"{base}/versions/1/parse"),
        ben.get(f"{base}/versions/1/download"),
        ben.get(f"{base}/versions/1/download", params={"format": "pdf"}),
        ben.get(f"{base}/versions/1/profile-changes"),
        ben.post(
            f"{base}/versions/1/apply-to-profile",
            json={"profile_version": 1, "changes": ["skills"]},
        ),
        ben.post(f"{base}/read-again"),
        ben.delete(f"/api/auth/sessions/{session}"),
    ]
    assert [r.status_code for r in attempts] == [404] * len(attempts)
    assert ana.get(base).json() == before
    assert ana.get("/api/auth/me").status_code == 200


def test_every_data_route_requires_login():
    public = {
        "/api/health",
        "/api/auth/register",
        "/api/auth/resend-verification",
        "/api/auth/verify-email",
        "/api/auth/login",
        "/api/auth/forgot-password",
        "/api/auth/reset-password",
        "/api/email/unsubscribe",
        "/api/email/unsubscribe/one-click",
        "/api/email/webhooks/resend",
    }
    anonymous = TestClient(app)
    checked = 0
    for path, operations in app.openapi()["paths"].items():
        if path in public:
            continue
        url = path.replace("{version_no}", "1").replace("{name}", "filled")
        for name in (
            "resume_id",
            "session_id",
            "company_id",
            "job_id",
            "schedule_id",
            "application_id",
            "interview_id",
            "answer_id",
        ):
            url = url.replace(f"{{{name}}}", "00000000-0000-0000-0000-000000000000")
        for method in operations:
            r = anonymous.request(method.upper(), url, json={})
            assert r.status_code == 401, (method, path, r.status_code)
            checked += 1
    assert checked >= 20


def test_export_and_account_deletion(new_user):
    ana, ben = new_user("ana@example.com"), new_user("ben@example.com")
    for c in (ana, ben):
        c.post("/api/resumes", files={"file": ("cv.pdf", pdf())})

    with zipfile.ZipFile(io.BytesIO(ana.get("/api/account/export").content)) as z:
        data = json.loads(z.read("data.json"))
        assert data["account"]["email"] == "ana@example.com"
        assert z.read(data["resumes"][0]["versions"][0]["file"]).startswith(b"%PDF")
    assert "ben@example.com" not in json.dumps(data)

    assert ana.post("/api/account/delete", json={"password": "wrong"}).status_code == 400
    assert ana.post("/api/account/delete", json={"password": PASSWORD}).status_code == 204
    assert ana.get("/api/auth/me").status_code == 401
    r = ana.post("/api/auth/login", json={"email": "ana@example.com", "password": PASSWORD})
    assert r.status_code == 401
    # Only Ben's file is left
    assert len([f for f in get_store().backend.root.rglob("*") if f.is_file()]) == 1
    assert len(ben.get("/api/resumes").json()) == 1
