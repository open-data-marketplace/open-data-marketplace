"""External credentials delegate current permissions without exposing reusable secrets."""

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.requests import Request

from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.external_agents import service
from app.external_agents.model import ExternalAgent, ExternalAgentToken
from app.external_agents.schemas import ExternalAgentTokenCreate
from app.main import app
from app.mcp import service as mcp_service
from app.mcp.tools import _execute
from app.users.model import User


def test_expiry_and_metadata_validation():
    # Temporary lifetimes require future timezone-aware dates and meaningful identity.
    for data in (
        {"name": " ", "description": "Agent"},
        {"name": "Agent", "description": " "},
        {
            "name": "Agent",
            "description": "Test",
            "expires_at": datetime.now(UTC) - timedelta(seconds=1),
        },
        {"name": "Agent", "description": "Test", "expires_at": "2099-01-01T00:00:00"},
    ):
        with pytest.raises(ValidationError):
            ExternalAgentTokenCreate.model_validate(data)


def test_generation_stores_digest_and_permanent_lifetime():
    # Only the create response can recover a high-entropy bearer credential.
    db = MagicMock()
    record, token = service.create_token(
        db,
        User(id=1, role="admin"),
        ExternalAgentTokenCreate(name="Agent", description="Discovery", domain_id=1),
    )
    assert len(token) == 47 and token.startswith("mkt_")
    assert record.token_hash != token and len(record.token_hash) == 64
    assert record.expires_at is None
    assert record.created_by_id == 1
    db.commit.assert_called_once()


@pytest.mark.parametrize(
    "condition",
    [
        "missing",
        "expired",
        "revoked",
        "unconfigured",
        "disabled",
        "domain_deleted",
        "malformed",
    ],
)
def test_inactive_credentials_are_rejected(condition):
    # Missing authority, disabled identities and inactive secrets cannot reach a tool.
    db = MagicMock()
    record = ExternalAgentToken(created_by_id=1)
    agent = ExternalAgent(
        id=3,
        domain_id=2,
        name="Scoped agent",
        description="Read metadata",
        domain_role="reader",
        enabled=True,
        permissions=[],
    )
    record.agent = None if condition == "unconfigured" else agent
    if condition == "disabled":
        agent.enabled = False
    if condition == "domain_deleted":
        agent.domain_id = None
    record.expires_at = None
    record.revoked_at = None
    if condition == "expired":
        record.expires_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(
            seconds=1
        )
    if condition == "revoked":
        record.revoked_at = datetime.now(UTC).replace(tzinfo=None)
    db.scalar.return_value = None if condition == "missing" else record
    with pytest.raises(HTTPException) as error:
        service.authenticate_token(
            db,
            "Basic credential"
            if condition == "malformed"
            else "Bearer mkt_" + "a" * 43,
        )
    assert error.value.status_code == 401


def test_bearer_header_reaches_mcp_service(monkeypatch):
    # Tool adapters forward bearer authentication for read and action tools alike.
    run = MagicMock(return_value="ok")
    monkeypatch.setattr(mcp_service, "run_authenticated", run)
    request = Request({"type": "http", "headers": [(b"authorization", b"Bearer test")]})
    operation = MagicMock()
    assert (
        asyncio.run(_execute("data_product_execute_access_request", request, operation))
        == "ok"
    )
    assert run.call_args.args == (None, operation, "Bearer test")
    assert run.call_args.kwargs["tool_name"] == "data_product_execute_access_request"


def test_invalid_bearer_never_falls_back_to_cookie(monkeypatch):
    # A browser cookie must not silently replace an invalid supplied agent identity.
    db = MagicMock()
    db.scalar.return_value = None
    sessions = MagicMock()
    sessions.return_value.__enter__.return_value = db
    monkeypatch.setattr(mcp_service, "SessionLocal", sessions)
    operation = MagicMock()
    with pytest.raises(HTTPException):
        mcp_service.run_authenticated("browser-cookie", operation, "Bearer invalid")
    operation.assert_not_called()


def test_settings_require_admin_session():
    # Bearer credentials cannot use REST settings, and guests cannot manage agents.
    previous = app.dependency_overrides.copy()
    try:
        db = MagicMock()
        app.dependency_overrides[get_db] = lambda: db
        client = TestClient(app)
        assert (
            client.get(
                "/admin/external-agent-tokens",
                headers={"Authorization": "Bearer mkt_invalid"},
            ).status_code
            == 401
        )
        app.dependency_overrides[get_current_user] = lambda: User(id=1, role="guest")
        assert client.get("/admin/external-agent-tokens").status_code == 403
        assert (
            client.post(
                "/admin/external-agent-tokens",
                json={"name": "Agent", "description": "Test", "domain_id": 1},
            ).status_code
            == 403
        )
        assert client.delete("/admin/external-agent-tokens/1").status_code == 403
        # Every lifecycle endpoint rejects guests before reading or writing credential records.
        assert (
            client.patch(
                "/admin/external-agent-tokens/1", json={"expires_at": None}
            ).status_code
            == 403
        )
        assert client.post("/admin/external-agent-tokens/1/expire").status_code == 403
        assert client.delete("/admin/external-agent-tokens/1/entry").status_code == 403
        assert client.delete("/admin/external-agent-tokens/inactive").status_code == 403
        db.commit.assert_not_called()
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


@pytest.mark.parametrize(
    "change",
    [
        {"domain_id": 0},
        {"domain_role": "admin"},
        {"permissions": ["execute_sql"]},
        {"permissions": ["data_product_execute_access_request.approve"]},
        {"permissions": ["data_asset_search", "data_asset_search"]},
    ],
)
def test_agent_configuration_rejects_escalation_and_unknown_grants(change):
    # Identity configuration cannot invent platform roles, write actions or ambiguous duplicate grants.
    with pytest.raises(ValidationError):
        ExternalAgentTokenCreate.model_validate(
            {
                "name": "Scoped agent",
                "description": "Metadata",
                "domain_id": 2,
                **change,
            }
        )
