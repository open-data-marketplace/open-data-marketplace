"""Request-status discovery never accepts caller identity or expands ownership by role."""

import asyncio
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastmcp.tools import FunctionTool
from pydantic import ValidationError
from starlette.requests import Request

from app.authorization.principal import AgentPrincipal
from app.external_agents.permissions import (
    CALLER_READ_TOOLS,
    GLOBAL_READ_TOOLS,
    require_tool,
)
from app.mcp import access_status, service, tools


@pytest.mark.parametrize(
    "values",
    [
        dict(user_id=1),
        dict(agent_id=1),
        dict(contract_id=0),
        dict(limit=51),
        dict(offset=10001),
        dict(status="pending"),
    ],
)
def test_status_input_rejects_identity_spoofing_and_invalid_bounds(values):
    # Identity comes only from verified authentication, never tool arguments.
    with pytest.raises(ValidationError):
        access_status.GetAccessRequestStatusInput.model_validate(values)


def test_agent_status_does_not_query_human_contracts():
    # Even colliding user/agent numeric IDs and administrator-issued credentials confer no human ownership.
    db = MagicMock()
    actor = AgentPrincipal(
        1,
        2,
        "Agent",
        3,
        "lead_data_steward",
        frozenset({"data_product_list_access_requests"}),
    )
    db.scalar.return_value = 0
    db.scalars.return_value = []
    result = access_status.get_access_request_status(
        access_status.GetAccessRequestStatusInput(), db, actor
    )
    assert result.total == 0 and result.items == []
    query = str(db.scalar.call_args.args[0])
    assert "requested_by_agent_id =" in query
    assert "requested_by_user_id =" not in query
    with pytest.raises(HTTPException) as error:
        access_status.get_access_request_status(
            access_status.GetAccessRequestStatusInput(contract_id=1), db, actor
        )
    assert error.value.status_code == 404


def test_status_is_caller_scoped_read_with_explicit_grant_and_shared_authentication(
    monkeypatch,
):
    # The tool shares authentication/audit handling, but its authorization is ownership rather than domain.
    name = "data_product_list_access_requests"
    assert name in CALLER_READ_TOOLS and name not in GLOBAL_READ_TOOLS
    actor = AgentPrincipal(1, 2, "Agent", 3, "reader", frozenset({name}))
    require_tool(actor, name, None)
    with pytest.raises(HTTPException):
        require_tool(
            AgentPrincipal(1, 2, "Agent", 3, "reader", frozenset()), name, None
        )
    with pytest.raises(HTTPException):
        require_tool(actor, name, "submit")
    tool = asyncio.run(tools.mcp.get_tools())[name]
    assert isinstance(tool, FunctionTool)
    assert (
        tool.annotations
        and tool.annotations.read_only_hint
        and not tool.annotations.destructive_hint
    )
    db = MagicMock()
    operation = MagicMock(return_value="result")
    monkeypatch.setattr(access_status, "get_access_request_status", operation)
    boundary = MagicMock(
        side_effect=lambda _cookie, operation, *_auth, **_context: operation(db, actor)
    )
    monkeypatch.setattr(service, "run_authenticated", boundary)
    data = access_status.GetAccessRequestStatusInput()
    assert (
        asyncio.run(tool.fn(data, Request({"type": "http", "headers": []}))) == "result"
    )
    operation.assert_called_once_with(data, db, actor)
    assert boundary.call_args.kwargs["tool_name"] == name
