"""Account suspension blocks every human entry point without removing ownership."""

from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core import security
from app.core.database.session import get_db
from app.core.dependencies import SESSION_COOKIE, get_current_user
from app.core.security import create_session_token
from app.main import app
from app.mcp import service as mcp
from app.semantic_index.retrieval import factory
from app.users import service
from app.users.model import User
from app.users.schemas import LoginRequest, UserUpdate


@pytest.mark.parametrize("entry", ["http", "stream", "mcp"])
@pytest.mark.parametrize("role", ["guest", "admin"])
def test_suspension_rejects_even_current_signed_sessions(entry, role, monkeypatch):
    # A disabled account cannot use a still-valid cookie through an alternate boundary.
    db = MagicMock()
    db.get.return_value = User(id=1, role=role, session_version=0, is_disabled=True)
    manager = MagicMock()
    manager.__enter__.return_value = db
    monkeypatch.setattr(factory, "SessionLocal", lambda: manager)
    monkeypatch.setattr(mcp, "SessionLocal", lambda: manager)
    operation = MagicMock()
    with pytest.raises(HTTPException) as error:
        if entry == "http":
            get_current_user(db, create_session_token(1))
        elif entry == "stream":
            factory.authenticated_streaming_context(create_session_token(1))
        else:
            mcp.run_authenticated(create_session_token(1), operation)
    assert error.value.status_code == 401
    operation.assert_not_called()


def test_disabled_login_does_not_issue_a_session(monkeypatch):
    # Use the usual invalid-credentials response without revealing account status.
    db = MagicMock()
    db.scalar.return_value = User(
        id=1, password="disabled-account-hash", is_disabled=True
    )
    verify = MagicMock(return_value=True)
    monkeypatch.setattr(security, "verify_password", verify)
    app.dependency_overrides[get_db] = lambda: db
    try:
        response = TestClient(app).post(
            "/auth/login", json={"username": "disabled", "password": "correct"}
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid username or password"
        assert SESSION_COOKIE not in response.cookies
        # A disabled account takes the dummy verification path even if it matches.
        verify.assert_called_once()
        assert verify.call_args.args[1] != "disabled-account-hash"
        db.commit.assert_not_called()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("disabled", [True, False])
@pytest.mark.parametrize("path", ["/users/2/status", "/api/users/2/status"])
def test_status_action_is_admin_only(disabled, path):
    # Guests cannot disable others, or re-enable themselves, even by forging requests.
    db = MagicMock()
    actor = User(id=2, role="guest")
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: actor
    try:
        response = TestClient(app).patch(path, json={"is_disabled": disabled})
        assert response.status_code == 403
        db.get.assert_not_called()
        db.commit.assert_not_called()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("disabled", [True, False])
def test_profile_update_cannot_bypass_admin_status_rule(disabled):
    # Self-edit permission never grants the ability to change the account's access state.
    db = MagicMock()
    with pytest.raises(HTTPException) as error:
        service.update_user(
            1,
            UserUpdate(username="reader", email="", is_disabled=disabled),
            db,
            User(id=1, role="guest"),
        )
    assert error.value.status_code == 403
    db.commit.assert_not_called()


def test_status_change_revokes_sessions_without_deleting_content():
    # Re-enabling also advances the generation so previously copied cookies stay revoked.
    db = MagicMock()
    db.scalars.return_value.all.return_value = [1]
    user = User(id=2, is_disabled=False, session_version=0)
    db.get.return_value = user
    admin = User(id=1, role="admin")
    service.set_account_status(2, True, db, admin)
    assert user.is_disabled
    service.set_account_status(2, False, db, admin)
    assert not user.is_disabled
    assert db.execute.call_count == 2
    assert "session_version=(users.session_version +" in str(
        db.execute.call_args.args[0]
    )
    db.delete.assert_not_called()
    assert db.commit.call_count == 2


def test_repeated_status_save_does_not_revoke_new_sessions():
    # An unchanged status is idempotent and does not sign out a freshly enabled account.
    db = MagicMock()
    db.scalars.return_value.all.return_value = [1]
    db.get.return_value = User(id=2, is_disabled=False)
    service.set_account_status(2, False, db, User(id=1, role="admin"))
    db.execute.assert_not_called()


def test_status_write_failure_rolls_back_with_safe_error():
    # Failed suspension must not be presented to an administrator as a successful save.
    db = MagicMock()
    db.scalars.return_value.all.return_value = [1]
    db.get.return_value = User(id=2, is_disabled=False)
    db.commit.side_effect = OperationalError("commit", {}, Exception("private detail"))
    with pytest.raises(HTTPException) as error:
        service.set_account_status(2, True, db, User(id=1, role="admin"))
    assert error.value.status_code == 503
    assert "private detail" not in error.value.detail
    db.rollback.assert_called_once()


def test_missing_status_target_is_not_found():
    # A removed account must not produce a successful suspension acknowledgement.
    db = MagicMock()
    db.scalars.return_value.all.return_value = [1]
    db.get.return_value = None
    with pytest.raises(HTTPException) as error:
        service.set_account_status(999, True, db, User(id=1, role="admin"))
    assert error.value.status_code == 404
    db.commit.assert_not_called()


def test_new_accounts_are_enabled():
    # Registration and administrator creation share the enabled default.
    assert User().is_disabled is False


@pytest.mark.parametrize(
    "payload", [{}, {"is_disabled": None}, {"is_disabled": True, "role": "admin"}]
)
def test_status_action_rejects_incomplete_or_unrelated_fields(payload):
    # Suspension is an explicit boolean decision and cannot smuggle other account changes.
    db = MagicMock()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: User(id=1, role="admin")
    try:
        response = TestClient(app).patch("/users/2/status", json=payload)
        assert response.status_code == 422
        db.commit.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_status_action_requires_authentication():
    # Anonymous requests cannot reach an administrator-only suspension action.
    assert (
        TestClient(app).patch("/users/2/status", json={"is_disabled": True}).status_code
        == 401
    )


def test_ordinary_profile_save_preserves_existing_suspension():
    # Updating an email or name must not implicitly restore account access.
    db = MagicMock()
    retained = User(id=2, is_disabled=True)
    db.get.return_value = retained
    service.update_user(
        2,
        UserUpdate(username="retained", email="updated@example.test"),
        db,
        User(id=1, role="admin"),
    )
    assert retained.is_disabled
    db.execute.assert_not_called()


def test_successful_local_login_records_utc_timestamp():
    # A local account's login history advances only after its credentials are verified.
    db = MagicMock()
    user = User(
        id=3,
        username="reader",
        password=security.hash_password("correct"),
        is_disabled=False,
    )
    db.scalar.return_value = user
    before = datetime.now(UTC)

    authenticated = service.login(
        LoginRequest.model_validate({"username": "reader", "password": "correct"}), db
    )

    after = datetime.now(UTC)
    assert authenticated.last_login_at is not None
    assert authenticated.last_login_at.tzinfo is None
    assert before <= authenticated.last_login_at.replace(tzinfo=UTC) <= after
    db.commit.assert_called_once()
    db.refresh.assert_called_once_with(user)


def test_failed_local_login_keeps_last_login_unchanged():
    # Rejected credentials must never make an account appear recently active.
    previous_login = datetime(2026, 10, 1, 8, 30)
    db = MagicMock()
    user = User(
        id=3,
        username="reader",
        password=security.hash_password("correct"),
        is_disabled=False,
        last_login_at=previous_login,
    )
    db.scalar.return_value = user

    with pytest.raises(HTTPException) as error:
        service.login(
            LoginRequest.model_validate(
                {"username": "reader", "password": "incorrect"}
            ),
            db,
        )

    assert error.value.status_code == 401
    assert user.last_login_at == previous_login
    db.commit.assert_not_called()


@pytest.mark.parametrize("operation", ["profile", "status"])
def test_administrator_cannot_disable_their_own_account(operation):
    # Account access controls cannot accidentally sign out the administrator making the change.
    db = MagicMock()
    admin = User(id=1, role="admin", is_disabled=False)
    db.scalars.return_value.all.return_value = [1, 2]
    db.get.return_value = admin

    with pytest.raises(HTTPException) as error:
        if operation == "profile":
            service.update_user(
                1,
                UserUpdate(username="admin", email="", is_disabled=True),
                db,
                admin,
            )
        else:
            service.set_account_status(1, True, db, admin)

    assert error.value.status_code == 409
    assert error.value.detail == "You cannot disable your own account"
    db.commit.assert_not_called()


def test_disabled_login_service_uses_safe_authentication_error():
    # Service callers receive the same denial as HTTP callers.
    db = MagicMock()
    db.scalar.return_value = User(is_disabled=True)
    with pytest.raises(HTTPException) as error:
        service.login(LoginRequest(username="disabled", password="correct"), db)
    assert error.value.status_code == 401
