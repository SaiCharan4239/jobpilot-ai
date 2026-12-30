"""What the security review found or confirmed. See SECURITY.md."""

import io
import os
import re
import subprocess
import sys
import time
import zipfile
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update

from app.connectors.http import FetchError, _get_once
from app.core.config import Settings
from app.core.db import SessionLocal, engine
from app.main import app
from app.models import AuditLog, User
from app.services.resume import isolated
from app.services.resume.extract import PDF, ExtractionError, extract
from app.worker import tasks
from tests.conftest import PASSWORD
from tests.samples import pdf
from tests.test_applying import add_job, ana, apply  # noqa: F401
from tests.test_tracking import add, meet

IDS = {
    "resume_id", "session_id", "company_id", "job_id", "schedule_id", "application_id",
    "interview_id", "answer_id",
}  # fmt: skip


def test_no_route_opens_another_users_data(new_user, ana):  # noqa: F811
    """Every route with an id, called by Ben with the ids of what belongs to Ana."""
    ben = new_user("ben@example.com")
    job = add_job()
    application = apply(ana, job)
    tracked = meet(ana, add(ana), datetime.now(UTC) + timedelta(days=2))
    answer = ana.post("/api/answers", json={"question": "Notice period", "value": "x"}).json()
    ids = {
        "resume_id": ana.get("/api/resumes").json()[0]["id"],
        "session_id": ana.get("/api/auth/sessions").json()[0]["id"],
        "company_id": ana.get("/api/companies").json()[0]["id"],
        "job_id": job,
        "schedule_id": ana.get("/api/automation").json()["schedules"][0]["id"],
        "application_id": application["id"],
        "interview_id": tracked["interviews"][0]["id"],
        "answer_id": answer["id"],
    }
    with engine.connect() as db:
        tables = db.execute(
            text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        ).scalars()
        tables = [t for t in tables if t not in ("alembic_version", "audit_logs")]

    def everything() -> dict:
        with engine.connect() as db:
            return {t: sorted(map(repr, db.execute(text(f"SELECT * FROM {t}")))) for t in tables}

    before, tried = everything(), 0
    for path, operations in app.openapi()["paths"].items():
        if not (named := set(re.findall(r"{(\w+)}", path)) & IDS):
            continue
        url = path.replace("{version_no}", "1").replace("{name}", "filled")
        for name in named:
            url = url.replace(f"{{{name}}}", ids[name])
        for method in operations:
            r = ben.request(method.upper(), url, json={})
            # 422 says only that the empty body is wrong, and is the same for ids that do not exist.
            nothing = r.status_code == 200 and r.text == "null"
            assert nothing or r.status_code in (404, 422), (method, path, r.status_code, r.text)
            none = re.sub(r"[0-9a-f-]{36}", "00000000-0000-0000-0000-000000000000", url)
            unknown = ben.request(method.upper(), none, json={})
            assert (unknown.status_code, unknown.text == "null") == (r.status_code, nothing)
            tried += 1
    assert tried >= 45
    assert everything() == before


def test_large_requests_are_refused_unread(client):
    big = b"x" * (7 * 1024 * 1024)
    r = client.post("/api/resumes", files={"file": ("cv.pdf", big)})
    assert r.status_code == 413
    # Without a stated length, it is counted while it arrives.
    chunks = (b"x" * 1024 * 1024 for _ in range(50))
    r = client.post("/api/profile", content=chunks, headers={"content-type": "application/json"})
    assert r.status_code in (405, 413)
    chunks = (b"x" * 1024 * 1024 for _ in range(50))
    r = TestClient(app).post("/api/auth/login", content=chunks)
    assert r.status_code == 413
    # The largest resume that is allowed still arrives, and is judged by its content.
    r = client.post("/api/resumes", files={"file": ("cv.pdf", b"x" * 5 * 1024 * 1024)})
    assert r.status_code == 415


def test_one_account_cannot_flood_the_server(client, monkeypatch):
    seen = []
    monkeypatch.setattr("app.api.deps.enforce", lambda *a: seen.append(a))
    client.get("/api/auth/me")
    assert seen[0][0] == "requests" and seen[0][2:] == (1500, 60)


def test_files_are_read_in_a_process_of_their_own():
    apart, here = isolated.extract_isolated(pdf(), PDF), extract(pdf(), PDF)
    assert apart == here and len(here.lines) > 5
    with pytest.raises(ExtractionError, match="could not be read"):
        isolated.extract_isolated(b"%PDF-1.7 broken", PDF)
    start = time.monotonic()
    with pytest.raises(ExtractionError, match="too long"):
        isolated.extract_isolated(pdf(), PDF, seconds=0.05)
    assert time.monotonic() - start < 5


def test_a_file_that_needs_too_much_memory_ends_only_its_reader(monkeypatch):
    real = subprocess.run
    code = "from app.services.resume.isolated import _limit_memory as l; l(); bytearray(3 << 30)"
    monkeypatch.setattr(
        subprocess, "run", lambda _, **k: real([sys.executable, "-c", code], **k | {"stderr": -3})
    )
    with pytest.raises(ExtractionError, match="could not be read"):
        isolated.extract_isolated(pdf(), PDF)


def test_a_document_that_unpacks_to_gigabytes(client):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("word/document.xml", b"<w>" + b" " * (70 * 1024 * 1024))
    assert len(out.getvalue()) < 200_000
    r = client.post("/api/resumes", files={"file": ("cv.docx", out.getvalue())})
    assert r.status_code == 413


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/", "https://127.0.0.1/", "https://[::1]/", "https://169.254.169.254/",
        "https://localhost/", "https://postgres/", "https://db.internal/", "https://a@example.com/",
        "https://example.com:8000/", "file:///etc/passwd", "https://2130706433/",
    ],
)  # fmt: skip
def test_addresses_inside_the_server_are_not_read(url):
    with pytest.raises(FetchError, match="Only https|not a public"):
        _get_once(url, 1000)


def test_a_name_that_leads_inside_is_not_read(monkeypatch):
    from app.connectors import http

    for address in ("10.0.0.5", "172.18.0.2", "192.168.1.1", "100.64.0.1", "fd00::1", "0.0.0.0"):
        found = [(2, 1, 6, "", (address, 443)), (2, 1, 6, "", ("93.184.216.34", 443))]
        monkeypatch.setattr(http.socket, "getaddrinfo", lambda *_, f=found, **__: f)
        with pytest.raises(FetchError, match="not a public"):
            http._public_address("jobs.example.com")


def test_writes_from_other_sites_are_refused(client):
    for headers in ({"origin": "https://evil.example"}, {"sec-fetch-site": "cross-site"},
                    {"origin": "null"}):  # fmt: skip
        r = client.post("/api/auth/logout", headers=headers)
        assert r.status_code == 403
    assert client.get("/api/auth/me").status_code == 200


def test_the_session_ends_with_the_password(new_user):
    phone = new_user("ana@example.com")
    laptop = TestClient(app)
    login = {"email": "ana@example.com", "password": PASSWORD}
    r = laptop.post("/api/auth/login", json=login)
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    change = {"current_password": PASSWORD, "new_password": "another long password"}
    assert laptop.post("/api/auth/change-password", json=change).status_code == 204
    assert phone.get("/api/auth/me").status_code == 401
    assert laptop.get("/api/auth/me").status_code == 200


LIVE = {
    "environment": "production", "frontend_url": "https://jobs.example.com",
    "trusted_proxy_hops": 1, "email_provider": "resend", "resend_api_key": "x",
    "tasks_eager": False, "browser_sandbox": True, "database_url": "postgresql+psycopg://a:b@db/x",
}  # fmt: skip


def test_unsafe_production_settings_do_not_start():
    assert Settings(**LIVE).cookie_secure
    for unsafe in (
        {"frontend_url": "http://jobs.example.com"},
        {"email_provider": "file"},
        {"trusted_proxy_hops": 0},
        {"tasks_eager": True},
        {"browser_sandbox": False},
        {"database_url": "postgresql+psycopg://jobpilot:jobpilot@db/jobpilot"},
    ):
        with pytest.raises(ValueError):
            Settings(**LIVE | unsafe)


def test_the_documentation_is_not_public_in_production():
    code = (
        "from app.main import app; from fastapi.testclient import TestClient as T; c = T(app);"
        "print([c.get(p).status_code for p in ('/api/docs', '/api/openapi.json')])"
    )
    env = {
        "ENVIRONMENT": "production", "FRONTEND_URL": "https://jobs.example.com",
        "TRUSTED_PROXY_HOPS": "1", "EMAIL_PROVIDER": "resend", "RESEND_API_KEY": "x",
        "TASKS_EAGER": "false", "BROWSER_SANDBOX": "true", "DATABASE_URL": "postgresql+psycopg://a:b@db/x",
    }  # fmt: skip
    done = subprocess.run(
        [sys.executable, "-c", code], env=os.environ | env, capture_output=True, text=True
    )
    assert done.stdout.strip() == "[404, 404]", done.stderr


def test_clean_up_forgets_unconfirmed_accounts(new_user):
    new_user("ana@example.com")
    body = {"email": "typo@example.com", "password": PASSWORD}
    assert TestClient(app).post("/api/auth/register", json=body).status_code == 202
    old = datetime.now(UTC) - timedelta(days=31)
    tasks.clean_up()
    with SessionLocal() as db:
        assert len(db.scalars(select(User)).all()) == 2
        db.execute(update(User).values(created_at=old))
        db.execute(update(AuditLog).values(created_at=datetime.now(UTC) - timedelta(days=366)))
        db.commit()
    tasks.clean_up()
    with SessionLocal() as db:
        assert [u.email for u in db.scalars(select(User))] == ["ana@example.com"]
        assert db.scalars(select(AuditLog)).all() == []
