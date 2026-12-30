"""Tests run against a real PostgreSQL database, created fresh and built by the migrations."""

import os
import re
import shutil
import tempfile
from email import message_from_bytes, policy
from pathlib import Path

import httpx
import psycopg
import pytest
from cryptography.fernet import Fernet

ADMIN_URL = os.environ.get(
    "TEST_ADMIN_DATABASE_URL", "postgresql://jobpilot:jobpilot@localhost:5432/postgres"
)
TEST_DB = os.environ.get("TEST_DATABASE", "jobpilot_test")
_tmp = tempfile.mkdtemp(prefix="jobpilot-test-")
os.environ.update(
    ENVIRONMENT="test",
    FRONTEND_URL="http://testserver",
    DATABASE_URL=ADMIN_URL.replace("postgresql://", "postgresql+psycopg://").rsplit("/", 1)[0]
    + f"/{TEST_DB}",
    REDIS_URL=os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/15"),
    ENCRYPTION_KEYS=Fernet.generate_key().decode(),
    STORAGE_BACKEND="local",
    STORAGE_LOCAL_PATH=f"{_tmp}/storage",
    EMAIL_PROVIDER="file",
    EMAIL_OUTBOX_PATH=f"{_tmp}/outbox",
    ANTHROPIC_API_KEY="",
    EMBEDDINGS_ENABLED="false",
    SPONSOR_REGISTERS_ENABLED="false",
    TASKS_EAGER="true",
)

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.db import SessionLocal, engine  # noqa: E402
from app.core.ratelimit import get_redis  # noqa: E402
from app.main import app  # noqa: E402
from tests.ats import FakeAts  # noqa: E402

PASSWORD = "correct horse battery"


@pytest.fixture(scope="session", autouse=True)
def _database():
    with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
        conn.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        conn.execute(f"CREATE DATABASE {TEST_DB}")
    command.upgrade(Config(str(Path(__file__).parent.parent / "alembic.ini")), "head")
    yield
    engine.dispose()


@pytest.fixture(autouse=True)
def _clean():
    yield
    with SessionLocal() as db:
        db.execute(text("TRUNCATE users, audit_logs, companies, sponsor_registers CASCADE"))
        db.commit()
    get_redis().flushdb()
    shutil.rmtree(f"{_tmp}/storage", ignore_errors=True)
    for file in Path(f"{_tmp}/outbox").glob("*.eml"):
        file.unlink()


@pytest.fixture
def outbox():
    def read(to: str) -> list:
        files = sorted(Path(f"{_tmp}/outbox").glob("*.eml"))
        messages = [message_from_bytes(f.read_bytes(), policy=policy.default) for f in files]
        return [m for m in messages if m["To"] == to]

    return read


def link_token(message) -> str:
    match = re.search(r"token=([\w-]+)", message.get_body(("plain",)).get_content())
    assert match
    return match.group(1)


@pytest.fixture
def new_user(outbox):
    """Register and verify a user through the API; returns a client with that session."""

    def make(email: str) -> TestClient:
        client = TestClient(app)
        r = client.post("/api/auth/register", json={"email": email, "password": PASSWORD})
        assert r.status_code == 202, r.text
        token = link_token(outbox(email)[-1])
        r = client.post("/api/auth/verify-email", json={"token": token, "password": PASSWORD})
        assert r.status_code == 204, r.text
        return client

    return make


@pytest.fixture
def client(new_user):
    return new_user("ana@example.com")


@pytest.fixture
def ats(monkeypatch):
    fake = FakeAts()
    for module in (
        "connectors.platforms", "connectors.enterprise", "services.discovery.resolve"
    ):  # fmt: skip
        monkeypatch.setattr(f"app.{module}.get_json", fake)
    monkeypatch.setattr("app.connectors.http._get_once", fake.page)
    monkeypatch.setattr("app.browser.render.Renderer.render", fake.render)
    return fake


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise AssertionError("Tests must not use the network")

    monkeypatch.setattr("httpx.stream", refuse)
    monkeypatch.setattr("app.connectors.http._robots", {})
    monkeypatch.setattr("app.connectors.http._transport", httpx.MockTransport(refuse))
