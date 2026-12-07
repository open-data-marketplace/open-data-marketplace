"""Verify new credentials and grandfathered active accounts against the current MySQL schema."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.core.database.session import SessionLocal, engine
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token, hash_password
from app.main import app
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database at Alembic head",
)


@pytest.fixture(params=["DEVELOPMENT", "PRODUCTION"])
def local_accounts(monkeypatch, request):
    # Seed an existing weak credential without running it through the new-account contract.
    monkeypatch.setenv("ENV", request.param)
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "true")
    monkeypatch.setenv("AUTH_MODE", "local")
    monkeypatch.setenv("OIDC_ENABLED", "false")
    prefix = f"password-{uuid4().hex}"
    old_hash = hash_password("a")
    with SessionLocal() as db:
        legacy = User(username=prefix, email="legacy@example.test", password=old_hash)
        admin = User(
            username=prefix + "-admin",
            email="admin@example.test",
            password=hash_password("Old-Admin-Password9!"),
            role="admin",
        )
        db.add_all([legacy, admin])
        db.commit()
        identity, admin_id = legacy.id, admin.id
    try:
        yield prefix, identity, old_hash, admin_id
    finally:
        # Delete only accounts owned by this scenario, leaving every other test's data untouched.
        with SessionLocal() as db, db.begin():
            db.execute(
                delete(User).where(User.username.startswith(prefix, autoescape=True))
            )


def test_existing_account_keeps_login_and_profile_access_until_password_replacement(
    local_accounts,
):
    # Weak legacy passwords remain usable until the account owner explicitly supplies a replacement.
    name, identifier, old_hash, _admin_id = local_accounts
    client = TestClient(
        app, base_url="https://marketplace.example", headers={"X-Marketplace-CSRF": "1"}
    )
    try:
        assert (
            client.post(
                "/auth/login", json={"username": name, "password": "a"}
            ).status_code
            == 200
        )
        old_cookie = client.cookies[SESSION_COOKIE]
        profile = {"username": name, "email": "updated@example.test"}
        assert client.put(f"/users/{identifier}", json=profile).status_code == 200
        assert (
            client.put(
                f"/users/{identifier}", json={**profile, "password": "a"}
            ).status_code
            == 422
        )
        with SessionLocal() as db:
            assert db.get_one(User, identifier).password == old_hash
            assert db.get_one(User, identifier).session_version == 0
        assert (
            client.post(
                "/auth/login", json={"username": name, "password": "a"}
            ).status_code
            == 200
        )
        assert (
            client.put(
                f"/users/{identifier}",
                json={**profile, "password": "New-Password9!", "current_password": "a"},
            ).status_code
            == 200
        )
        # A real password replacement still revokes old cookies and preserves the acting browser's access.
        assert client.get("/auth/me").status_code == 200
        replay = TestClient(app, base_url="https://marketplace.example")
        try:
            replay.cookies.set(SESSION_COOKIE, old_cookie)
            assert replay.get("/auth/me").status_code == 401
        finally:
            replay.close()
        assert (
            client.post(
                "/auth/login", json={"username": name, "password": "a"}
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/auth/login", json={"username": name, "password": "New-Password9!"}
            ).status_code
            == 200
        )
    finally:
        client.close()


def test_registration_and_administrator_creation_require_complex_passwords(
    local_accounts,
    monkeypatch,
):
    # Opt in to enrolment so both creation APIs can exercise the password policy.
    monkeypatch.setenv("REGISTRATION_ENABLED", "true")
    # Both creation APIs reject weak secrets while saving strong secrets only as password hashes.
    prefix, _identifier, _old_hash, admin_id = local_accounts
    client = TestClient(
        app, base_url="https://marketplace.example", headers={"X-Marketplace-CSRF": "1"}
    )
    administrator = TestClient(
        app, base_url="https://marketplace.example", headers={"X-Marketplace-CSRF": "1"}
    )
    try:
        registration = {
            "username": prefix + "-registered",
            "firstname": "Test",
            "lastname": "Reader",
            "email": "r@example.test",
            "password": "a",
            "password_confirmation": "a",
        }
        assert client.post("/auth/register", json=registration).status_code == 422
        response = client.post(
            "/auth/register",
            json={
                **registration,
                "password": "New-Password9!",
                "password_confirmation": "New-Password9!",
            },
        )
        assert response.status_code == 201, response.text
        administrator.cookies.set(SESSION_COOKIE, create_session_token(admin_id))
        creation = {
            "username": prefix + "-created",
            "email": "c@example.test",
            "password": "a",
        }
        assert administrator.post("/users", json=creation).status_code == 422
        response = administrator.post(
            "/users", json={**creation, "password": "New-Password9!"}
        )
        assert response.status_code == 201, response.text
        assert (
            client.post(
                "/auth/login",
                json={"username": creation["username"], "password": "New-Password9!"},
            ).status_code
            == 200
        )
    finally:
        client.close()
        administrator.close()
