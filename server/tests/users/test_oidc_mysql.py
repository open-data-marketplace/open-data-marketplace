"""PostgreSQL constraints, concurrent JIT creation, session and authorization checks."""

import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, inspect, select, text

from app.core.database.session import SessionLocal, engine
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token
from app.main import app
from app.users.model import User
from app.users.oidc_model import OidcFlow
from app.users.oidc_service import consume_flow, provision_user, save_flow
from app.users.oidc_settings import AuthSettings
from tests.users.test_oidc import CONFIG, TENANT

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="Requires the isolated PostgreSQL _test database and latest migrations",
)


@pytest.fixture
def account():
    # Unique subjects allow committed concurrency tests without touching other accounts.
    subject = str(uuid4())
    claims = {
        "tid": TENANT,
        "oid": subject,
        "email": f"oidc-{subject}@example.test",
        "given_name": "Alice",
        "family_name": "Example",
        "name": "Alice Example",
    }
    yield claims
    with SessionLocal() as db:
        db.execute(
            delete(User).where(
                User.external_subject_id.in_((subject, f"google-{subject}"))
            )
        )
        db.commit()


def settings(**changes):
    return AuthSettings.model_validate({**CONFIG, **changes})


def test_first_login_sync_preserves_roles_and_ownership(account):
    with SessionLocal() as db:
        user = provision_user(db, account, settings())
        identifier, username = user.id, user.username
        assert user.role == "guest" and not user.is_disabled
        assert user.email == account["email"]
        assert username == account["email"].split("@")[0]
        assert user.firstname == "Alice" and user.lastname == "Example"
        assert user.display_name == "Alice Example"
        assert user.last_login_at is not None
        assert user.identity_provider == "entra"
        assert user.external_tenant_id == TENANT
        user.role = "admin"
        db.commit()
        updated = provision_user(
            db,
            {
                **account,
                "email": "changed@example.test",
                "given_name": "Alicia",
                "family_name": None,
            },
            settings(oidc_sync_user_profile=True),
        )
        assert updated.id == identifier and updated.username == username
        assert updated.email == "changed@example.test" and updated.firstname == "Alicia"
        assert updated.lastname == "Example" and updated.role == "admin"
        unchanged = provision_user(
            db,
            {**account, "given_name": "Ignored"},
            settings(),
        )
        assert unchanged.firstname == "Alicia"
        assert (
            db.scalar(
                select(text("count(*)"))
                .select_from(User)
                .where(User.external_subject_id == account["oid"])
            )
            == 1
        )


def test_shared_email_keeps_local_entra_and_google_accounts_separate(account):
    # A shared email and username prefix must never override the immutable provider identity.
    google = settings(oidc_issuer_url="https://accounts.google.com")
    google_claims = {
        **account,
        "sub": f"google-{account['oid']}",
        "email_verified": True,
    }
    with SessionLocal() as db:
        local = User(
            username=account["email"].split("@")[0],
            email=account["email"],
            password="unused",
            role="guest",
        )
        db.add(local)
        db.commit()
        local_id = local.id
        try:
            entra_user = provision_user(db, account, settings())
            google_user = provision_user(db, google_claims, google)
            assert len({local_id, entra_user.id, google_user.id}) == 3
            assert len({local.username, entra_user.username, google_user.username}) == 3
            assert entra_user.username.startswith(local.username + "-")
            assert google_user.username.startswith(local.username + "-")
            assert entra_user.email == google_user.email == local.email
            assert local.identity_provider is None
            assert provision_user(db, account, settings()).id == entra_user.id
            assert provision_user(db, google_claims, google).id == google_user.id
        finally:
            db.delete(local)
            db.commit()


def test_google_provisioning_uses_subject_and_verified_profile(account):
    # Google can create and synchronize the same Guest without Entra tenant/object claims.
    google = settings(
        oidc_issuer_url="https://accounts.google.com", oidc_sync_user_profile=True
    )
    claims = {
        "sub": f"google-{account['oid']}",
        "email": account["email"],
        "email_verified": True,
        "name": "Google Example",
    }
    with SessionLocal() as db:
        with pytest.raises(HTTPException):
            provision_user(db, {**claims, "email_verified": False}, google)
        user = provision_user(db, claims, google)
        assert (
            user.identity_provider == "google"
            and user.external_tenant_id == "accounts.google.com"
        )
        assert user.external_subject_id == claims["sub"] and user.role == "guest"
        identifier = user.id
        updated = provision_user(
            db, {**claims, "email": "changed-google@example.test"}, google
        )
        assert (
            updated.id == identifier and updated.email == "changed-google@example.test"
        )
        assert updated.display_name == "Google Example"


def test_disabled_and_unrecognized_users_are_denied(account):
    with SessionLocal() as db:
        with pytest.raises(HTTPException, match="403"):
            provision_user(db, account, settings(oidc_auto_provision=False))
        with pytest.raises(HTTPException, match="403"):
            provision_user(db, {"tid": TENANT, "oid": account["oid"]}, settings())
        user = provision_user(db, account, settings())
        user.is_disabled = True
        db.commit()
        with pytest.raises(HTTPException, match="403"):
            provision_user(db, account, settings())
        db.refresh(user)
        assert user.is_disabled


def test_concurrent_first_logins_resolve_one_user(account):
    # Separate committed transactions exercise the unique identity constraint under contention.
    barrier = Barrier(2)

    def login():
        with SessionLocal() as db:
            barrier.wait(timeout=10)
            return provision_user(db, account, settings()).id

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: login(), range(2)))
    assert results[0] == results[1]


def test_sessions_enforce_authorization_expiry_and_logout(account):
    with SessionLocal() as db:
        user = provision_user(db, account, settings())
        identifier = user.id
    client = TestClient(app, headers={"X-Marketplace-CSRF": "1"})
    cookie = create_session_token(identifier)
    client.cookies.set(SESSION_COOKIE, cookie)
    assert client.get("/auth/me").status_code == 200
    assert client.get("/admin/users").status_code == 403
    assert client.post("/auth/logout").status_code == 204
    client.cookies.set(SESSION_COOKIE, cookie)
    assert client.get("/auth/me").status_code == 401
    client.cookies.set(SESSION_COOKIE, create_session_token(identifier, now=0))
    assert client.get("/auth/me").status_code == 401


def test_flow_is_encrypted_expiring_and_single_use():
    browser_token = secrets.token_urlsafe(32)
    payload = {
        "_state_entra_test": {
            "data": {"nonce": "private-nonce", "code_verifier": "private-verifier"}
        }
    }
    with SessionLocal() as db:
        save_flow(db, browser_token, payload)
        row = db.scalar(
            select(OidcFlow).where(OidcFlow.payload.not_like("%private-nonce%"))
        )
        assert row is not None
        assert row.token_hash != browser_token
        assert consume_flow(db, browser_token) == payload
        with pytest.raises(HTTPException):
            consume_flow(db, browser_token)
        save_flow(db, browser_token, payload)
        row = db.scalar(select(OidcFlow))
        assert row is not None
        row.expires_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=1)
        db.commit()
        with pytest.raises(HTTPException):
            consume_flow(db, browser_token)


def test_migration_constraints_match_models():
    # Metadata inspection proves the unique key exists on MySQL, not just the ORM model.
    constraints = inspect(engine).get_unique_constraints("users")
    assert any(
        set(c["column_names"])
        == {"identity_provider", "external_tenant_id", "external_subject_id"}
        for c in constraints
    )


def test_current_schema_preserves_local_account_without_oidc_identity():
    # Local accounts keep their credentials and optional SSO identity on the deployed schema.
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    username = "oidc-migration-" + uuid4().hex
    command.upgrade(config, "head")
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO users (username, password, email, role) VALUES (:name, 'preserved-hash', '', 'guest')"
                ),
                {"name": username},
            )
        command.upgrade(config, "head")
        with SessionLocal() as db:
            user = db.scalar(select(User).where(User.username == username))
            assert user is not None
            assert user.password == "preserved-hash" and user.role == "guest"
            assert user.identity_provider is None
            assert user.external_tenant_id is None and user.external_subject_id is None
    finally:
        command.upgrade(config, "head")
        with engine.begin() as connection:
            connection.execute(
                text("DELETE FROM users WHERE username=:name"), {"name": username}
            )
