"""Account changes preserve administration on the current migrated MySQL schema."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update

from app.core.database.session import SessionLocal, engine
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token
from app.main import app
from app.users import service
from app.users.model import User
from app.users.schemas import UserUpdate

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database at Alembic head",
)


@pytest.fixture
def administrators():
    # This scenario owns both administrators; another suite must not share its database concurrently.
    prefix = "last-admin-" + uuid4().hex
    with SessionLocal() as db:
        # Other suites may leave fixture administrators; restore their access after this closed scenario.
        existing_admin_ids = list(
            db.scalars(
                select(User.id).where(User.role == "admin", User.is_disabled.is_(False))
            )
        )
        db.execute(
            update(User)
            .where(User.id.in_(existing_admin_ids))
            .values(is_disabled=True, updated_at=User.updated_at)
        )
        users = [
            User(
                username=f"{prefix}-{index}",
                email="",
                password="unused-test-hash",
                role="admin",
                is_disabled=index == 1,
            )
            for index in range(2)
        ]
        db.add_all(users)
        db.commit()
        ids = [user.id for user in users]
    try:
        yield ids
    finally:
        # Cleanup removes only this scenario's accounts after all concurrent transactions finish.
        with SessionLocal() as db, db.begin():
            db.execute(delete(User).where(User.id.in_(ids)))
            db.execute(
                update(User)
                .where(User.id.in_(existing_admin_ids))
                .values(is_disabled=False, updated_at=User.updated_at)
            )


@pytest.mark.parametrize("action", ["status", "profile-status", "role", "combined"])
def test_last_enabled_administrator_cannot_remove_own_access(administrators, action):
    # A disabled administrator does not provide a fallback, and rejected edits remain atomic.
    identifier, _disabled_id = administrators
    with TestClient(app, headers={"X-Marketplace-CSRF": "1"}) as client:
        client.cookies.set(SESSION_COOKIE, create_session_token(identifier))
        if action == "status":
            response = client.patch(
                f"/users/{identifier}/status", json={"is_disabled": True}
            )
        else:
            payload: dict[str, str | bool] = {
                "username": "must-not-be-saved",
                "email": "changed@example.test",
            }
            if action in {"profile-status", "combined"}:
                payload["is_disabled"] = True
            if action in {"role", "combined"}:
                payload["role"] = "guest"
            response = client.put(f"/users/{identifier}", json=payload)
        assert response.status_code == 409, response.text
        expected = (
            "At least one enabled administrator must remain"
            if action == "role"
            else "You cannot disable your own account"
        )
        assert expected in response.json()["detail"]
        assert client.get("/auth/me").status_code == 200
    with SessionLocal() as db:
        user = db.get_one(User, identifier)
        assert user.role == "admin" and not user.is_disabled
        assert user.session_version == 0
        assert user.email == "" and user.username != "must-not-be-saved"


def test_enable_replacement_before_demoting_original_administrator(administrators):
    # A last administrator can appoint an enabled successor and then relinquish the role.
    first, second = administrators
    with SessionLocal() as db:
        actor = db.get_one(User, first)
        service.set_account_status(second, False, db, actor)
        user = service.update_user(
            first,
            UserUpdate(username=actor.username, email="", role="guest"),
            db,
            actor,
        )
        assert user.role == "guest"
        assert db.get_one(User, second).is_disabled is False


@pytest.mark.parametrize(
    "actions",
    [
        ("status", "status"),
        ("role", "role"),
        ("status", "role"),
        ("delete-other", "delete-other"),
    ],
)
def test_concurrent_administrators_cannot_remove_all_access(administrators, actions):
    # Both requests authenticate before either edit, reproducing stale authorization and snapshots.
    first, second = administrators
    with SessionLocal() as db, db.begin():
        db.get_one(User, second).is_disabled = False
    ready = Barrier(2)

    def change(identifier, other, action):
        # Independent connections contend through the same service paths used by the API.
        with SessionLocal() as db:
            actor = db.get_one(User, identifier)
            ready.wait(timeout=10)
            try:
                if action == "delete-other":
                    service.delete_user(other, db, actor)
                elif action == "status":
                    service.set_account_status(identifier, True, db, actor)
                else:
                    service.update_user(
                        identifier,
                        UserUpdate(username=actor.username, email="", role="guest"),
                        db,
                        actor,
                    )
                return 200
            except HTTPException as error:
                return error.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(change, first, second, actions[0]),
            pool.submit(change, second, first, actions[1]),
        ]
        results = [future.result(timeout=20) for future in futures]
    # Self-suspension is rejected before the last-administrator race is evaluated.
    both_self_suspend = actions == ("status", "status")
    assert sorted(results) in (
        ([409, 409],) if both_self_suspend else ([200, 409], [200, 403])
    )
    with SessionLocal() as db:
        enabled = db.scalars(
            select(User.id).where(User.role == "admin", User.is_disabled.is_(False))
        ).all()
        assert len(enabled) == (2 if both_self_suspend else 1)


def test_stale_guest_profile_cannot_demote_new_last_administrator(administrators):
    # A profile opened before promotion cannot later undo the only remaining admin role.
    first, second = administrators
    with SessionLocal() as db, db.begin():
        db.get_one(User, second).role = "guest"
        db.get_one(User, second).is_disabled = False
    with SessionLocal() as stale:
        successor = stale.get_one(User, second)
        assert successor.role == "guest"
        with SessionLocal() as db:
            actor = db.get_one(User, first)
            service.update_user(
                second,
                UserUpdate(username=successor.username, email="", role="admin"),
                db,
                actor,
            )
            service.update_user(
                first,
                UserUpdate(username=actor.username, email="", role="guest"),
                db,
                actor,
            )
        with pytest.raises(HTTPException) as error:
            service.update_user(
                second,
                UserUpdate(username=successor.username, email="", role="guest"),
                stale,
                successor,
            )
        assert error.value.status_code == 409
    with SessionLocal() as db:
        assert db.get_one(User, second).role == "admin"
