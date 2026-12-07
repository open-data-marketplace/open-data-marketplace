"""Transport validation and authorization for the administrator investigation surface."""

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.audit import explorer
from app.audit.explorer_schemas import AuditSearch
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.users.model import User


@pytest.fixture
def api():
    # Route tests cannot touch the development catalogue, even on authentication errors.
    previous = app.dependency_overrides.copy()
    db = MagicMock()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: User(id=7, role="admin")
    try:
        yield TestClient(app), db
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


def test_subject_discovery_and_cache_control(api):
    # Every canonical subject is discoverable without exposing event payloads.
    client, db = api
    response = client.get("/admin/audit-log/subjects")
    assert response.status_code == 200
    assert len(response.json()) == 14
    assert response.headers["cache-control"] == "no-store"
    db.execute.assert_not_called()


@pytest.mark.parametrize(
    "path", ["records", "records/1", "statistics", "subjects", "export"]
)
def test_non_admin_cannot_read_any_explorer_surface(api, path):
    # Historical values, counts and downloads all enforce server authorization.
    client, db = api
    app.dependency_overrides[get_current_user] = lambda: User(id=8, role="guest")
    response = client.get("/admin/audit-log/" + path)
    assert response.status_code == 403
    assert response.headers["cache-control"] == "no-store"
    db.execute.assert_not_called()
    db.scalar.assert_not_called()


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 101},
        {"source": "browser"},
        {"outcome": "cancelled"},
        {"subject_type": "anything"},
        {"actor_kind": "robot"},
        {"operation": "invented"},
        {"q": "x" * 256},
        {"subject_id": "1"},
        {"actor_id": "1"},
        {"date_from": "2026-01-01"},
        {"date_from": "2020-01-01T00:00:00Z", "date_to": "2026-01-01T00:00:00Z"},
    ],
)
def test_query_validation_rejects_unbounded_or_invalid_inputs(api, params):
    # Invalid criteria never silently widen the search or reach the database.
    client, db = api
    response = client.get("/admin/audit-log/records", params=params)
    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"
    db.execute.assert_not_called()


def test_transport_flattens_all_filters(api, monkeypatch):
    # Query-model flattening must not accidentally require an opaque filters parameter.
    client, _ = api
    called = MagicMock(
        side_effect=lambda *args: (_ for _ in ()).throw(ValueError("captured"))
    )
    monkeypatch.setattr(explorer, "search_records", called)
    with pytest.raises(ValueError, match="captured"):
        client.get(
            "/admin/audit-log/records",
            params={
                "q": "abc",
                "subject_type": "data_product",
                "subject_id": "9",
                "actor_kind": "assistant",
                "actor_id": "marketplace-assistant",
                "source": "assistant",
                "outcome": "success",
                "operation": "update",
                "data_domain_id": 1,
                "application_domain_id": 2,
                "limit": 10,
            },
        )
    filters = called.call_args.args[2]
    assert isinstance(filters, AuditSearch)
    assert filters.subject_id == "9" and filters.actor_id == "marketplace-assistant"
    assert filters.data_domain_id == 1 and filters.application_domain_id == 2
    assert called.call_args.args[4] == 10


@pytest.mark.parametrize(
    "path", ["records", "records/1", "statistics", "subjects", "export"]
)
def test_anonymous_and_bearer_cannot_use_explorer(api, path):
    # External credentials cannot bypass browser-session administration.
    client, _ = api
    del app.dependency_overrides[get_current_user]
    assert client.get("/admin/audit-log/" + path).status_code == 401
    assert (
        client.get(
            "/admin/audit-log/" + path, headers={"Authorization": "Bearer invalid"}
        ).status_code
        == 401
    )
