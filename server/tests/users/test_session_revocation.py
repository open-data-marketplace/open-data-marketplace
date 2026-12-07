"""Signed cookies must pass the saved account generation at every entry point."""

from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import OperationalError

from app.core.dependencies import get_current_user
from app.core.security import create_session_token, read_session_claims
from app.mcp import service as mcp
from app.semantic_index.retrieval import factory
from app.users import service
from app.users.model import User


@pytest.mark.parametrize("entry", ["http", "stream", "mcp"])
def test_revoked_cookie_rejected_by_every_authentication_entry(entry, monkeypatch):
    # Replaying a valid signature is insufficient after an account signs out.
    db = MagicMock()
    db.get.return_value = User(id=1, session_version=2)
    manager = MagicMock()
    manager.__enter__.return_value = db
    monkeypatch.setattr(factory, "SessionLocal", lambda: manager)
    monkeypatch.setattr(mcp, "SessionLocal", lambda: manager)
    cookie = create_session_token(1, session_version=1)
    operation = MagicMock()
    with pytest.raises(HTTPException) as error:
        if entry == "http":
            get_current_user(db, cookie)
        elif entry == "stream":
            factory.authenticated_streaming_context(cookie)
        else:
            mcp.run_authenticated(cookie, operation)
    assert error.value.status_code == 401
    operation.assert_not_called()


def test_generation_cannot_be_removed_or_changed():
    # Versionless and tampered tokens cannot select an older authentication rule.
    cookie = create_session_token(42, session_version=3)
    user, expiry, version, signature = cookie.split(".")
    claims = read_session_claims(cookie)
    assert claims is not None and claims.session_version == 3
    assert read_session_claims(f"{user}.{expiry}.{signature}") is None
    assert (
        read_session_claims(f"{user}.{expiry}.{int(version) + 1}.{signature}") is None
    )


def test_failed_logout_rolls_back_and_reports_retry():
    # A database failure must not be reported as successful server-side sign-out.
    db = MagicMock()
    db.get.return_value = User(id=1, username="alice", role="guest")
    db.commit.side_effect = OperationalError("commit", {}, Exception("private detail"))
    with pytest.raises(HTTPException) as error:
        service.revoke_sessions(create_session_token(1), db)
    assert error.value.status_code == 503
    assert "private detail" not in error.value.detail
    db.rollback.assert_called_once()


def test_removed_account_logout_needs_no_database_write():
    # A cookie left behind by a deleted account must not require a fictitious audit actor.
    db = MagicMock()
    db.get.return_value = None
    service.revoke_sessions(create_session_token(1), db)
    db.execute.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize("cookie", [None, "invalid", "1.9999999999.signature"])
def test_anonymous_logout_needs_no_database_write(cookie):
    # Sign-out stays idempotent for missing, malformed or legacy cookies.
    db = MagicMock()
    service.revoke_sessions(cookie, db)
    db.execute.assert_not_called()
    db.commit.assert_not_called()
