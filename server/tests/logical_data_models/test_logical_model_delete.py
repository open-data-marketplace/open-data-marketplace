"""Deletion authority and HTTP failures protect model ownership independently of the UI."""

from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from psycopg.errors import DeadlockDetected
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.authorization.contributions import ContributionDecision
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.logical_data_models import delete_service, import_service
from app.logical_data_models.model import LogicalDataModel
from app.main import app
from app.users.model import User


@pytest.fixture(autouse=True)
def enabled_contributions(monkeypatch):
    # Fake-session tests isolate existing authority; PostgreSQL policy tests exercise configured restrictions.
    monkeypatch.setattr(
        "app.logical_data_models.import_service.availability",
        lambda *args: ContributionDecision(allowed=True),
    )


@pytest.mark.parametrize(
    "role,disabled,data_id,app_id,data_allowed,app_ids,expected",
    [
        ("admin", False, None, None, False, set(), True),
        ("admin", True, 1, 2, True, {2}, False),
        ("user", False, None, None, True, {2}, False),
        ("user", False, 1, None, True, set(), True),
        ("user", False, 1, None, False, set(), False),
        ("user", False, None, 2, False, {2}, True),
        ("user", False, None, 2, True, set(), False),
        ("user", False, 1, 2, True, {2}, True),
        ("user", False, 1, 2, True, set(), False),
        ("user", False, 1, 2, False, {2}, False),
    ],
)
def test_deletion_requires_every_domain(
    role, disabled, data_id, app_id, data_allowed, app_ids, expected
):
    # Maintaining one team's contents does not authorize removing the other team's assignment.
    actor = User(id=1, role=role, is_disabled=disabled)
    model = LogicalDataModel(data_domain_id=data_id, application_domain_id=app_id)
    with patch.object(
        import_service.policy, "can_manage_catalog_domain", return_value=data_allowed
    ):
        assert (
            import_service.can_delete_logical_data_model(
                MagicMock(spec=Session), actor, model, app_ids
            )
            is expected
        )


@pytest.mark.parametrize(
    "missing,disabled,expected", [(True, False, 404), (False, True, 403)]
)
def test_missing_and_disabled_deletion(missing, disabled, expected):
    # Neither an absent model nor a disabled account can reach destructive writes.
    db = MagicMock(spec=Session)
    db.scalar.return_value = None if missing else LogicalDataModel(id=7)
    with pytest.raises(HTTPException) as error:
        delete_service.delete_model(
            db, User(id=1, role="admin", is_disabled=disabled), 7
        )
    assert error.value.status_code == expected
    db.delete.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize(
    "failure",
    [
        IntegrityError("private SQL", {}, Exception("private database details")),
        OperationalError("private SQL", {}, DeadlockDetected("private database error")),
    ],
)
def test_database_conflicts_roll_back_and_are_sanitized(failure):
    # A partial deletion cannot become a success or expose internal SQL when commit fails.
    db = MagicMock(spec=Session)
    model = LogicalDataModel(id=7)
    db.scalar.return_value = model
    db.commit.side_effect = failure
    state = import_service.State(model, [], [], [], [], [])
    with (
        patch.object(import_service, "model_state", return_value=state),
        patch.object(delete_service, "set_audit_actor"),
        patch.object(delete_service, "write_audit_event"),
        pytest.raises(HTTPException) as error,
    ):
        delete_service.delete_model(db, User(id=1, role="admin", is_disabled=False), 7)
    assert error.value.status_code == 409
    assert "private" not in error.value.detail
    db.rollback.assert_called_once()


def test_delete_http_contract_and_positive_identity():
    # The API returns an empty 204 only after the application command succeeds.
    actor = User(id=1, role="admin", is_disabled=False)
    db = MagicMock(spec=Session)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: actor
    try:
        with (
            patch.object(delete_service, "delete_model") as remove,
            TestClient(app) as client,
        ):
            response = client.delete("/logical-data-models/7")
            assert response.status_code == 204 and response.content == b""
            remove.assert_called_once_with(db, actor, 7)
            assert client.delete("/logical-data-models/0").status_code == 422
            remove.side_effect = HTTPException(403, "Not authorized")
            assert client.delete("/logical-data-models/7").status_code == 403
    finally:
        app.dependency_overrides.clear()
