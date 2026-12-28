from sqlalchemy import text

from app.core.db import SessionLocal

PERSONAL = {"full_name": "Ana Kovac", "phone": "+49 151 0000", "linkedin_url": "linkedin.com/in/a"}


def patch(client, version, **sections):
    return client.patch("/api/profile", json={"base_version": version, **sections})


def test_update_creates_versions_and_keeps_history(client):
    start = client.get("/api/profile").json()
    assert start["version_no"] == 1 and start["completeness"]["percent"] == 0

    r = patch(client, 1, personal=PERSONAL, preferences={"target_roles": ["Data Analyst"]})
    assert r.status_code == 200, r.text
    assert r.json()["version_no"] == 2
    assert r.json()["profile"]["personal"]["linkedin_url"] == "https://linkedin.com/in/a"

    r = patch(client, 2, preferences={"target_roles": ["Nurse"], "target_countries": ["ae", "SG"]})
    assert r.json()["preferences"]["target_countries"] == ["AE", "SG"]
    assert r.json()["profile"]["personal"]["full_name"] == "Ana Kovac"  # untouched section

    old = client.get("/api/profile/versions/2").json()
    assert old["preferences"]["target_roles"] == ["Data Analyst"]
    history = client.get("/api/profile/versions").json()
    assert [(v["version_no"], v["changed_sections"]) for v in history] == [
        (3, ["preferences"]),
        (2, ["personal", "preferences"]),
        (1, ["created"]),
    ]


def test_saving_without_changes_adds_no_version(client):
    patch(client, 1, personal=PERSONAL)
    assert patch(client, 2, personal=PERSONAL).json()["version_no"] == 2


def test_stale_edit_is_refused(client):
    patch(client, 1, personal=PERSONAL)
    r = patch(client, 1, personal={"full_name": "Someone Else"})
    assert (r.status_code, r.json()["detail"]["code"]) == (409, "stale_version")
    assert client.get("/api/profile").json()["profile"]["personal"]["full_name"] == "Ana Kovac"


def test_restore_copies_an_old_version_forward(client):
    patch(client, 1, personal=PERSONAL, preferences={"target_cities": ["Berlin"]})
    patch(client, 2, personal={"full_name": "Changed"}, preferences={})
    r = client.post("/api/profile/versions/2/restore", json={"base_version": 3})
    assert r.json()["version_no"] == 4
    assert r.json()["profile"]["personal"]["full_name"] == "Ana Kovac"
    assert r.json()["preferences"]["target_cities"] == ["Berlin"]
    assert len(client.get("/api/profile/versions").json()) == 4


def test_information_can_be_removed(client):
    patch(client, 1, experience=[{"company": "Fabrikam", "title": "Cook"}], personal=PERSONAL)
    r = patch(client, 2, experience=[], personal={"full_name": "Ana Kovac", "phone": ""})
    assert r.json()["profile"]["experience"] == []
    assert r.json()["profile"]["personal"]["phone"] is None


def test_bad_values_are_refused(client):
    bad = [
        {"personal": {"portfolio_url": "javascript:alert(1)"}},
        {"personal": {"nationality": "XX"}},
        {"preferences": {"min_salary": 100}},
        {"preferences": {"min_salary": -1, "salary_currency": "EUR"}},
        {"preferences": {"work_modes": ["moon"]}},
        {"unknown_section": {}},
    ]
    for body in bad:
        assert patch(client, 1, **body).status_code == 422, body


def test_no_nationality_or_visa_status_is_assumed(client):
    body = client.get("/api/profile").json()
    assert body["profile"]["personal"]["nationality"] is None
    auth = body["profile"]["work_authorization"]
    assert auth["requires_sponsorship"] is None and auth["authorized_countries"] == []


def test_profile_is_encrypted_at_rest(client):
    patch(client, 1, personal=PERSONAL)
    with SessionLocal() as db:
        for table in ("user_profiles", "user_profile_versions"):
            blobs = db.execute(text(f"SELECT document FROM {table}")).scalars()
            assert all(b"Kovac" not in bytes(b) for b in blobs)
