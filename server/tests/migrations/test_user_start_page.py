"""Verify account start-page storage on an isolated PostgreSQL catalogue."""

from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token
from app.main import app


def test_start_page_storage_and_account_contract(
    migration_catalogue: tuple[Engine, Config], catalogue_routing
) -> None:
    engine, _config = migration_catalogue
    with engine.begin() as connection:
        # Seed a user with responsibilities in just one of two Data Domains.
        user_id = connection.execute(
            text("""
            INSERT INTO users (username, email, password)
            VALUES ('start-page-user', 'user@example.test', 'unused') RETURNING id
            """)
        ).scalar_one()
        other_owner = connection.execute(
            text("""
            INSERT INTO users (username, email, password)
            VALUES ('other-owner', 'owner@example.test', 'unused') RETURNING id
            """)
        ).scalar_one()
        assigned, unassigned = (
            connection.execute(
                text("""
                INSERT INTO domain (name, description, functional_owner_id)
                VALUES ('Customer', '', :owner), ('Human Resources', '', :other)
                RETURNING id
                """),
                {"owner": user_id, "other": other_owner},
            )
            .scalars()
            .all()
        )
        connection.execute(
            text("""
            INSERT INTO user_domain_responsibility (user_id, domain_id, role)
            VALUES (:user, :domain, 'data_domain_owner'), (:user, :domain, 'steward')
            """),
            {"user": user_id, "domain": assigned},
        )
    path = "/auth/preferences/start-page"
    with catalogue_routing(migration_catalogue):
        client = TestClient(app, headers={"X-Marketplace-CSRF": "1"})
        assert client.put(path, json={"start_domain_id": assigned}).status_code == 401
        client.cookies.set(SESSION_COOKIE, create_session_token(user_id))
        assert client.get("/auth/session").json()["start_domain_id"] is None
        assert client.put(path, json={"start_domain_id": unassigned}).status_code == 422
        assert client.put(path, json={"start_domain_id": "1"}).status_code == 422
        saved = client.put(path, json={"start_domain_id": assigned})
        assert saved.status_code == 200
        assert saved.json()["start_domain_id"] == assigned
        assert client.get("/auth/me").json()["start_domain_id"] == assigned
        assert all(
            "start_domain_id" not in user for user in client.get("/users").json()
        )

        # A user can explicitly return to Home and later save another preference.
        assert (
            client.put(path, json={"start_domain_id": None}).json()["start_domain_id"]
            is None
        )
        assert client.put(path, json={"start_domain_id": assigned}).status_code == 200
        with engine.begin() as connection:
            connection.execute(
                text(
                    "DELETE FROM user_domain_responsibility WHERE domain_id = :domain"
                ),
                {"domain": assigned},
            )
        assert client.get("/auth/session").json()["start_domain_id"] is None
        with engine.begin() as connection:
            connection.execute(
                text("DELETE FROM domain WHERE id = :id"), {"id": assigned}
            )
            assert (
                connection.execute(
                    text("SELECT start_domain_id FROM users WHERE id = :id"),
                    {"id": user_id},
                ).scalar_one()
                is None
            )
