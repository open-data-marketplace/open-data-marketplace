"""Verify suspension, preserved ownership and the additive migration on MySQL 8."""

from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import delete, inspect, select, text
from sqlalchemy.orm import Session

from app.core.database.session import SessionLocal, engine, get_db
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token, hash_password
from app.domains.model import Domain
from app.main import app
from app.users.model import User

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL test database; run migration tests sequentially",
)


def test_suspension_preserves_ownership_and_revokes_cookies_after_reenable():
    # Independent requests must observe committed account state and session revocation.
    prefix = f"suspension-{uuid4().hex}"
    with SessionLocal() as db:
        admin = User(
            username=f"{prefix}-admin", password="unused", email="", role="admin"
        )
        member = User(
            username=prefix,
            password=hash_password("review-password"),
            email="",
            role="guest",
        )
        db.add_all([admin, member])
        db.flush()
        domain = Domain(name=prefix, description="", functional_owner_id=member.id)
        db.add(domain)
        db.commit()
        admin_id, member_id, domain_id = admin.id, member.id, domain.id
    administrator = TestClient(app, headers={"X-Marketplace-CSRF": "1"})
    reader = TestClient(app, headers={"X-Marketplace-CSRF": "1"})
    administrator.cookies.set(SESSION_COOKIE, create_session_token(admin_id))
    old_cookie = create_session_token(member_id)
    reader.cookies.set(SESSION_COOKIE, old_cookie)
    try:
        assert reader.get("/auth/me").status_code == 200
        response = administrator.patch(
            f"/users/{member_id}/status", json={"is_disabled": True}
        )
        assert response.status_code == 200, response.text
        assert response.json()["is_disabled"] is True
        assert reader.get("/auth/me").status_code == 401
        assert reader.get("/api/domains").status_code == 401
        assert reader.post("/agent/conversations").status_code == 401
        assert (
            reader.post(
                "/auth/login", json={"username": prefix, "password": "review-password"}
            ).status_code
            == 401
        )
        with SessionLocal() as db:
            assert (
                db.scalar(
                    select(Domain.functional_owner_id).where(Domain.id == domain_id)
                )
                == member_id
            )
            saved = db.get(User, member_id)
            assert saved is not None and saved.session_version == 1
        # Directory reads still resolve retained owners, while new owner searches omit them.
        assert member_id in {
            row["id"]
            for row in administrator.get(f"/users/identities?ids={member_id}").json()
        }
        options = administrator.get(f"/users/search?search={prefix}").json()
        assert member_id not in {row["id"] for row in options["items"]}
        response = administrator.patch(
            f"/users/{member_id}/status", json={"is_disabled": False}
        )
        assert response.status_code == 200
        reader.cookies.set(SESSION_COOKIE, old_cookie)
        assert reader.get("/auth/me").status_code == 401
        assert (
            reader.post(
                "/auth/login", json={"username": prefix, "password": "review-password"}
            ).status_code
            == 200
        )
        assert reader.get("/auth/me").status_code == 200
        assert (
            reader.patch(
                f"/users/{member_id}/status", json={"is_disabled": True}
            ).status_code
            == 403
        )
    finally:
        # Remove only uniquely named review records, preserving all unrelated test fixtures.
        with SessionLocal() as db, db.begin():
            db.execute(delete(Domain).where(Domain.id == domain_id))
            db.execute(delete(User).where(User.id.in_([admin_id, member_id])))


def test_status_in_profile_save_is_atomic_with_user_details():
    # Settings save both profile details and suspension in one transaction.
    with engine.connect() as connection, connection.begin() as transaction:
        db = Session(bind=connection, join_transaction_mode="create_savepoint")
        admin = User(
            username=f"status-save-{uuid4().hex}",
            password="unused",
            email="",
            role="admin",
        )
        # A second administrator can suspend the profile atomically without self-suspending.
        backup = User(
            username=f"status-backup-{uuid4().hex}",
            password="unused",
            email="",
            role="admin",
        )
        db.add_all([admin, backup])
        db.commit()
        app.dependency_overrides[get_db] = lambda: db
        client = TestClient(app, headers={"X-Marketplace-CSRF": "1"})
        client.cookies.set(SESSION_COOKIE, create_session_token(backup.id))
        try:
            response = client.put(
                f"/users/{admin.id}",
                json={
                    "username": admin.username,
                    "email": "changed@example.test",
                    "is_disabled": True,
                },
            )
            assert response.status_code == 200, response.text
            assert response.json()["email"] == "changed@example.test"
            assert response.json()["is_disabled"] is True
            client.cookies.set(SESSION_COOKIE, create_session_token(admin.id))
            assert client.get("/auth/me").status_code == 401
        finally:
            app.dependency_overrides.clear()
            db.close()
            transaction.rollback()


def test_current_suspension_schema_preserves_account_defaults():
    # Validate the schema deployed after all migrations, without downgrading current models.
    config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    command.upgrade(config, "head")
    username = f"suspension-default-{uuid4().hex}"
    column = next(
        item
        for item in inspect(engine).get_columns("users")
        if item["name"] == "is_disabled"
    )
    assert column["nullable"] is False
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO users (username, password, email) VALUES (:name, 'unchanged-hash', '')"
                ),
                {"name": username},
            )
        with engine.connect() as connection:
            row = connection.execute(
                text("SELECT password, is_disabled FROM users WHERE username=:name"),
                {"name": username},
            ).one()
            assert row.password == "unchanged-hash"
            assert row.is_disabled == 0
    finally:
        with engine.begin() as connection:
            connection.execute(
                text("DELETE FROM users WHERE username=:name"), {"name": username}
            )
