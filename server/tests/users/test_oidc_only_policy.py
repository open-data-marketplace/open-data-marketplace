"""Deployment policy protects local credentials without removing Marketplace profiles."""

from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.core.database.session import SessionLocal, engine
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token, hash_password, verify_password
from app.main import app
from app.users import service
from app.users.model import User
from app.users.oidc_service import provision_user
from app.users.oidc_settings import AuthSettings
from app.users.schemas import DBModel, LoginRequest, RegisterRequest, UserUpdate
from scripts.reset_password import reset_password
from tests.users.test_oidc import CONFIG, TENANT

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL 16+ test database",
)


@pytest.fixture(params=["local", "hybrid", "oidc"])
def accounts(monkeypatch, request, committed_catalogue):
    # Existing password accounts and their cookies survive a policy switch unchanged.
    for key, value in CONFIG.items():
        monkeypatch.setenv(key.upper(), str(value))
    monkeypatch.setenv("AUTH_MODE", request.param)
    monkeypatch.setenv("OIDC_ENABLED", str(request.param != "local"))
    monkeypatch.setenv("REGISTRATION_ENABLED", "true")
    monkeypatch.setenv("ENV", "DEVELOPMENT")
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "false")
    prefix = f"oidc-policy-{uuid4().hex}"
    with SessionLocal() as db, db.begin():
        admin = User(
            username=prefix + "-admin",
            email="admin@example.test",
            role="admin",
            password=hash_password("Original-Password9!"),
        )
        owner = User(
            username=prefix,
            email="owner@example.test",
            role="guest",
            password=hash_password("Original-Password9!"),
        )
        db.add_all([admin, owner])
        db.flush()
        identifiers = admin.id, owner.id
    try:
        yield request.param, prefix, identifiers
    finally:
        # Remove only scenario-owned profiles after all API and service checks finish.
        with SessionLocal() as db, db.begin():
            db.execute(
                delete(User).where(User.username.startswith(prefix, autoescape=True))
            )


@pytest.mark.parametrize("prefix", ["", "/api"])
def test_local_creation_and_login_follow_deployment_policy(accounts, prefix):
    # Both route mounts must reject an authenticated administrator's local-account creation.
    mode, name, (admin_id, _owner_id) = accounts
    expected = 403 if mode == "oidc" else 201
    with TestClient(app, headers={"X-Marketplace-CSRF": "1"}) as client:
        client.cookies.set(SESSION_COOKIE, create_session_token(admin_id))
        creation = {
            "username": name + "-created",
            "email": "created@example.test",
            "password": "New-Password9!",
        }
        response = client.post(prefix + "/users", json=creation)
        assert response.status_code == expected, response.text
        if mode == "oidc":
            assert response.json() == {"detail": "Local authentication is disabled"}
        registration = {
            **creation,
            "username": name + "-registered",
            "firstname": "Test",
            "lastname": "Reader",
            "password_confirmation": creation["password"],
        }
        assert (
            client.post(prefix + "/auth/register", json=registration).status_code
            == expected
        )
        client.cookies.clear()
        response = client.post(
            prefix + "/auth/login",
            json={"username": name, "password": "Original-Password9!"},
        )
        assert response.status_code == (403 if mode == "oidc" else 200), response.text
    with SessionLocal() as db:
        # Refusal creates no profile, while permitted creation stores a usable hash.
        created = db.scalar(select(User).where(User.username == creation["username"]))
        registered = db.scalar(
            select(User).where(User.username == registration["username"])
        )
        if mode == "oidc":
            assert created is None and registered is None
        else:
            assert created is not None and verify_password(
                creation["password"], created.password
            )
            assert registered is not None


@pytest.mark.parametrize("prefix", ["", "/api"])
@pytest.mark.parametrize("actor", ["administrator", "owner"])
def test_password_writes_do_not_block_profile_or_role_edits(accounts, prefix, actor):
    # Existing sessions can still edit profiles; only explicit credential replacement is gated.
    mode, name, (admin_id, owner_id) = accounts
    actor_id = admin_id if actor == "administrator" else owner_id
    cookie = create_session_token(actor_id)
    profile = {"username": name, "email": "updated@example.test", "password": None}
    with TestClient(app, headers={"X-Marketplace-CSRF": "1"}) as client:
        client.cookies.set(SESSION_COOKIE, cookie)
        assert client.get(prefix + "/auth/me").status_code == 200
        assert client.put(f"{prefix}/users/{owner_id}", json=profile).status_code == 200
        replacement = {
            **profile,
            "email": "password-write@example.test",
            "password": "New-Password9!",
            "current_password": "Original-Password9!",
        }
        response = client.put(f"{prefix}/users/{owner_id}", json=replacement)
        assert response.status_code == (403 if mode == "oidc" else 200), response.text
        with SessionLocal() as db:
            saved = db.get_one(User, owner_id)
            assert verify_password(
                "Original-Password9!" if mode == "oidc" else "New-Password9!",
                saved.password,
            )
            assert saved.session_version == (0 if mode == "oidc" else 1)
            assert saved.email == (
                profile["email"] if mode == "oidc" else replacement["email"]
            )
        if mode == "oidc":
            assert response.json() == {"detail": "Local authentication is disabled"}
            assert client.get(prefix + "/auth/me").status_code == 200
            assert client.cookies[SESSION_COOKIE] == cookie
        if actor == "administrator":
            # Promoting another profile remains available independently of its credential type.
            response = client.put(
                f"{prefix}/users/{owner_id}", json={**profile, "role": "admin"}
            )
            assert response.status_code == 200, response.text
            assert response.json()["role"] == "admin"


def test_services_and_operator_reset_cannot_bypass_policy(accounts):
    # Reusable entry points enforce the same policy even without routing through FastAPI.
    mode, name, (admin_id, owner_id) = accounts
    if mode != "oidc":
        with SessionLocal() as db, db.begin():
            reset_password(db, name, "Recovery-Password9!")
        with SessionLocal() as db:
            assert verify_password(
                "Recovery-Password9!", db.get_one(User, owner_id).password
            )
        return
    db = MagicMock()
    admin = User(id=admin_id, role="admin", is_disabled=False)
    data = {
        "username": name,
        "email": "owner@example.test",
        "password": "New-Password9!",
    }
    operations = [
        lambda: service.create_user(DBModel(**data), db, admin),
        lambda: service.register(
            RegisterRequest(
                **data,
                firstname="Test",
                lastname="Reader",
                password_confirmation=data["password"],
            ),
            db,
        ),
        lambda: service.login(
            LoginRequest(username=name, password=data["password"]), db
        ),
        lambda: service.update_user(owner_id, UserUpdate(**data), db, admin),
    ]
    for operation in operations:
        with pytest.raises(HTTPException) as error:
            operation()
        assert error.value.status_code == 403
    with pytest.raises(ValueError, match="Local authentication is disabled"):
        reset_password(db, name, "Recovery-Password9!")
    db.add.assert_not_called()
    db.commit.assert_not_called()
    db.scalar.assert_not_called()
    with SessionLocal() as persisted:
        assert verify_password(
            "Original-Password9!", persisted.get_one(User, owner_id).password
        )


@pytest.mark.parametrize("provider", ["entra", "google"])
@pytest.mark.parametrize("accounts", ["hybrid", "oidc"], indirect=True)
def test_oidc_only_provisioning_preserves_stable_marketplace_profiles(
    accounts, provider
):
    # OIDC provisioning remains independent of the local-account creation service.
    mode, name, _identifiers = accounts
    settings = AuthSettings.model_validate(
        {
            **CONFIG,
            "auth_mode": mode,
            **(
                {"oidc_issuer_url": "https://accounts.google.com"}
                if provider == "google"
                else {}
            ),
        }
    )
    subject = str(uuid4())
    claims = {
        "tid": TENANT,
        "oid": subject,
        "sub": subject,
        "email_verified": True,
        "email": name + "-sso@example.test",
        "given_name": "Test",
        "family_name": "Reader",
    }
    with SessionLocal() as db:
        user = provision_user(db, claims, settings)
        identifier = user.id
        assert user.identity_provider == provider and user.role == "guest"
        # The existing schema stores an unreachable random hash for SSO profiles, never a local credential.
        initial_hash = user.password
        assert not verify_password("Original-Password9!", initial_hash)
        assert user.firstname == "Test" and user.lastname == "Reader"
        user.role = "admin"
        db.commit()
        returning = provision_user(db, claims, settings)
        assert returning.id == identifier and returning.role == "admin"
        assert returning.password == initial_hash
    with TestClient(app) as client:
        client.cookies.set(SESSION_COOKIE, create_session_token(identifier))
        response = client.get("/api/auth/me")
        assert response.status_code == 200
        assert response.json()["id"] == identifier
