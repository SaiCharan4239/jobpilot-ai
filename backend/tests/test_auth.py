from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import text, update

from app.api import deps
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.main import app
from app.models import EmailToken
from tests.conftest import PASSWORD, link_token

EMAIL = "ana@example.com"


def post(client, path, **body):
    return client.post(f"/api/auth/{path}", json=body)


def test_registration_needs_verification_before_login(outbox):
    c = TestClient(app)
    assert post(c, "register", email="Ana@Example.com", password=PASSWORD).status_code == 202
    r = post(c, "login", email=EMAIL, password=PASSWORD)
    assert (r.status_code, r.json()["detail"]["code"]) == (403, "email_not_verified")

    token = link_token(outbox(EMAIL)[0])
    assert post(c, "verify-email", token=token, password="wrong password").status_code == 400
    r = post(c, "verify-email", token=token, password=PASSWORD)
    assert r.status_code == 204
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert c.get("/api/auth/me").json()["email"] == EMAIL
    # Single use
    assert post(c, "verify-email", token=token, password=PASSWORD).status_code == 400


def test_only_invited_people_sign_up(outbox, monkeypatch):
    monkeypatch.setattr(get_settings(), "invited_emails", "Ana@example.com, ben@example.com")
    c = TestClient(app)
    r = post(c, "register", email="eve@example.com", password=PASSWORD)
    assert (r.status_code, r.json()["detail"]["code"]) == (403, "not_invited")
    assert not outbox("eve@example.com")
    assert post(c, "register", email=EMAIL, password=PASSWORD).status_code == 202


def test_registering_an_existing_address_reveals_nothing(new_user, outbox):
    new_user(EMAIL)
    c = TestClient(app)
    fresh = post(c, "register", email="new@example.com", password=PASSWORD)
    taken = post(c, "register", email=EMAIL, password="another password")
    assert (fresh.status_code, fresh.json()) == (taken.status_code, taken.json())
    assert "already have an account" in outbox(EMAIL)[-1]["Subject"]
    assert post(c, "login", email=EMAIL, password="another password").status_code == 401
    assert post(c, "login", email=EMAIL, password=PASSWORD).status_code == 204


def test_someone_else_cannot_preset_a_password(outbox):
    """An attacker signs up with the victim's address; the victim opens the emailed link."""
    c = TestClient(app)
    post(c, "register", email=EMAIL, password="attacker password")
    token = link_token(outbox(EMAIL)[-1])
    r = post(c, "verify-email", token=token, password="victim password")
    assert r.json()["detail"]["code"] == "wrong_password"
    assert post(c, "login", email=EMAIL, password="attacker password").status_code == 403


def test_logout_ends_the_session(client):
    cookie = client.cookies["jobpilot_session"]
    assert client.post("/api/auth/logout").status_code == 204
    replay = TestClient(app, cookies={"jobpilot_session": cookie})
    assert replay.get("/api/auth/me").status_code == 401


def test_password_reset_logs_out_everywhere(client, outbox):
    other = TestClient(app)
    assert post(other, "forgot-password", email=EMAIL).status_code == 202
    token = link_token(outbox(EMAIL)[-1])
    assert post(other, "reset-password", token=token, password="a brand new one").status_code == 204
    assert client.get("/api/auth/me").status_code == 401
    assert post(other, "login", email=EMAIL, password=PASSWORD).status_code == 401
    assert post(other, "login", email=EMAIL, password="a brand new one").status_code == 204
    assert post(other, "reset-password", token=token, password="again and again").status_code == 400


def test_forgot_password_for_unknown_address_looks_the_same(client, outbox):
    known = post(client, "forgot-password", email=EMAIL)
    unknown = post(client, "forgot-password", email="nobody@example.com")
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())
    assert outbox("nobody@example.com") == []


def test_expired_token_is_refused(client, outbox):
    post(client, "forgot-password", email=EMAIL)
    with SessionLocal() as db:
        db.execute(update(EmailToken).values(expires_at=text("now() - interval '1 second'")))
        db.commit()
    r = post(client, "reset-password", token=link_token(outbox(EMAIL)[-1]), password="x" * 12)
    assert r.json()["detail"]["code"] == "invalid_token"


def test_change_password_and_revoke_sessions(client):
    other = TestClient(app)
    post(other, "login", email=EMAIL, password=PASSWORD)
    listed = client.get("/api/auth/sessions").json()
    assert len(listed) == 2 and sum(s["is_current"] for s in listed) == 1

    r = post(client, "change-password", current_password="nope nope", new_password="n" * 12)
    assert r.status_code == 400
    r = post(client, "change-password", current_password=PASSWORD, new_password="n" * 12)
    assert r.status_code == 204
    assert other.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me").status_code == 200


def test_login_is_rate_limited():
    c = TestClient(app)
    codes = [post(c, "login", email=EMAIL, password="bad").status_code for _ in range(11)]
    assert codes == [401] * 10 + [429]


def test_cross_site_writes_are_refused(client):
    r = client.post("/api/auth/logout", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    r = client.post("/api/auth/logout", headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403
    assert client.get("/api/auth/me").status_code == 200


def test_validation_errors_do_not_echo_the_password():
    r = post(TestClient(app), "register", email=EMAIL, password="short")
    assert r.status_code == 422
    assert "short" not in r.text
    assert r.json()["detail"]["fields"][0]["path"] == "password"


def test_forged_forwarding_header_does_not_evade_the_limit():
    c = TestClient(app)
    codes = [
        c.post(
            "/api/auth/login",
            json={"email": f"user{i}@example.com", "password": "bad"},
            headers={"X-Forwarded-For": f"203.0.113.{i}"},
        ).status_code
        for i in range(31)
    ]
    assert codes[-1] == 429


def test_client_address_comes_from_the_trusted_proxy(monkeypatch):
    settings = get_settings().model_copy(update={"trusted_proxy_hops": 1})
    monkeypatch.setattr(deps, "get_settings", lambda: settings)
    request = SimpleNamespace(
        headers={"x-forwarded-for": "forged, 198.51.100.7"}, client=SimpleNamespace(host="10.0.0.1")
    )
    assert deps.client_ip(request) == "198.51.100.7"
