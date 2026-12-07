"""MCP log browsing is bounded, read-only and restricted to browser-session administrators."""

from datetime import datetime
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.mcp.log_query import list_mcp_invocations
from app.mcp.log_schemas import McpLogEntry
from app.users.model import User


@pytest.fixture
def mcp_api():
    # Exercise routing and authorization without letting contract tests touch a database.
    previous = app.dependency_overrides.copy()
    db = MagicMock()
    db.scalar.return_value = 0
    db.execute.return_value.mappings.return_value = []
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: User(id=7, role="admin")
    try:
        yield TestClient(app), db
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


def test_mcp_log_page_defaults_and_no_cache(mcp_api):
    # Opening Settings asks for the first 100 entries, never an unbounded retained history.
    client, _db = mcp_api
    response = client.get("/admin/mcp-log")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {"items": [], "total": 0, "offset": 0, "limit": 100}


@pytest.mark.parametrize(
    "params",
    [
        {"offset": -1},
        {"limit": 0},
        {"limit": 101},
        {"outcome": "export"},
        {"caller_kind": "system"},
        {"actor_search": "x" * 256},
        {"tool_search": "x" * 101},
    ],
)
def test_mcp_log_query_rejects_invalid_filters_and_page_sizes(mcp_api, params):
    # Invalid query values never reach SQL or accidentally turn into an unrestricted search.
    client, db = mcp_api
    assert client.get("/admin/mcp-log", params=params).status_code == 422
    db.execute.assert_not_called()


def test_mcp_log_guest_is_denied_before_queries(mcp_api):
    # Aggregate identity history is private even when a guest has a valid browser session.
    client, db = mcp_api
    app.dependency_overrides[get_current_user] = lambda: User(id=8, role="guest")
    assert client.get("/admin/mcp-log").status_code == 403
    db.execute.assert_not_called()
    with pytest.raises(HTTPException):
        list_mcp_invocations(db, User(id=8, role="guest"))
    db.scalar.assert_not_called()


def test_mcp_log_bearer_is_not_a_browser_session(mcp_api):
    # MCP credentials cannot read the administration MCP log endpoint or manage retained receipts.
    client, _db = mcp_api
    del app.dependency_overrides[get_current_user]
    assert (
        client.get(
            "/admin/mcp-log", headers={"Authorization": "Bearer invalid"}
        ).status_code
        == 401
    )


def test_mcp_log_timestamps_have_explicit_utc_for_browsers():
    # A naive MySQL UTC timestamp must not be interpreted as browser-local wall time.
    entry = McpLogEntry(
        id=1,
        timestamp=datetime(2026, 10, 22, 10, 30),
        caller_kind="user",
        username="alex",
        email="alex@example.test",
        agent_id=None,
        agent_name=None,
        domain_id=None,
        tool_name="data_management_search",
        action=None,
        correlation_id="reference",
        outcome="succeeded",
        status_code=200,
        duration_ms=25,
    )
    assert entry.model_dump(mode="json")["timestamp"] == "2026-10-22T10:30:00Z"
