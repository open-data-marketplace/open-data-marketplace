"""One public tool identity, exact grants, and rejection of obsolete names."""

import asyncio
import json
import re
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from fastmcp.tools import FunctionTool
from pydantic import ValidationError

from app.authorization.principal import AgentPrincipal
from app.external_agents.permissions import (
    SUPPORTED_PERMISSIONS,
    granted_tool_names,
    require_tool,
)
from app.external_agents.schemas import AgentConfiguration
from app.investigations import composition
from app.mcp import runtime, service
from app.mcp.naming import TOOL_NAMES, primary_subject
from tests.mcp.test_mcp_contract_audit import (
    VALID_INPUTS,
    call,
    call_envelope,
    response_body,
)
from tests.mcp.test_mcp_contract_audit import mcp_client as mcp_client

REGISTRY = asyncio.run(runtime.mcp.get_tools())
RETIRED_NAMES = {old: new for old, new in TOOL_NAMES.items() if old != new}


@pytest.mark.parametrize("name", REGISTRY)
def test_registered_tools_have_current_identity_and_documented_contract(name):
    # Every discoverable capability exposes one subject-owned, typed contract.
    tool = REGISTRY[name]
    assert isinstance(tool, FunctionTool)
    assert primary_subject(name)
    assert re.fullmatch(r"[a-z]+(?:_[a-z]+)+", name)
    assert tool.annotations is not None
    assert tool.output_schema is not None
    assert set(tool.parameters["properties"]) == {"input"}
    assert tool.description is not None
    assert all(
        section + ":" in tool.description
        for section in (
            "PURPOSE",
            "WHEN TO USE",
            "INPUTS",
            "OUTPUTS",
            "WORKS WITH",
            "WORKFLOW GUIDANCE",
            "LIMITATIONS",
        )
    )


def test_discovery_contains_one_registration_per_capability(mcp_client):
    # Discovery and invocation use the same names without historical duplicate operations.
    response = response_body(
        mcp_client.post("/", json={"jsonrpc": "2.0", "id": 55, "method": "tools/list"})
    )
    assert {tool["name"] for tool in response["result"]["tools"]} == set(REGISTRY)
    assert not set(RETIRED_NAMES) & set(REGISTRY)
    assert len(REGISTRY) == 70


@pytest.mark.parametrize("old,new", RETIRED_NAMES.items())
def test_retired_names_cannot_execute(mcp_client, monkeypatch, old, new):
    # Rejected historical names never open a database session or execute a checked operation.
    sessions = MagicMock()
    execute = AsyncMock()
    monkeypatch.setattr(service, "SessionLocal", sessions)
    monkeypatch.setattr(runtime, "_execute", execute)
    result = call_envelope(mcp_client, old, VALID_INPUTS[new])
    assert result["error"] == {
        "code": -32602,
        "message": "Tool not found or not available.",
    }
    assert "result" not in result
    sessions.assert_not_called()
    execute.assert_not_awaited()


@pytest.mark.parametrize("permission", SUPPORTED_PERMISSIONS)
def test_current_grants_allow_only_the_exact_tool_or_action(permission):
    # A configured grant cannot authorize adjacent capabilities or other workflow actions.
    principal = AgentPrincipal(1, 2, "synthetic", 3, "reader", frozenset([permission]))
    name, _, action = permission.partition(".")
    require_tool(principal, name, action or None)
    expected = (
        {name}
        if permission
        not in {
            "data_management_maturity:read",
            "data_management_maturity:enterprise_read",
        }
        else {permission}
    )
    assert granted_tool_names(principal) == expected
    for denied in SUPPORTED_PERMISSIONS:
        if denied != permission:
            tool, _, denied_action = denied.partition(".")
            with pytest.raises(HTTPException):
                require_tool(principal, tool, denied_action or None)


@pytest.mark.parametrize("old,new", RETIRED_NAMES.items())
def test_retired_grants_neither_authorize_nor_appear_in_discovery(old, new):
    # Stored historical spellings convey no current authority, even when bypassing settings validation.
    principal = AgentPrincipal(1, 2, "synthetic", 3, "reader", frozenset([old]))
    assert granted_tool_names(principal) == frozenset()
    with pytest.raises(HTTPException):
        require_tool(principal, new, None)
    with pytest.raises(HTTPException):
        require_tool(principal, old, None)
    with pytest.raises(ValidationError):
        AgentConfiguration(
            name="Synthetic", description="Exact grants", domain_id=1, permissions=[old]
        )


def test_settings_require_distinct_supported_grants():
    # Current settings persist exact selected grants and reject duplicate or invented actions.
    permissions = ["data_product_search", "data_product_execute_access_request.prepare"]
    assert AgentConfiguration(
        name="Synthetic",
        description="Exact grants",
        domain_id=1,
        permissions=permissions,
    ).permissions == sorted(permissions)
    for invalid in (
        [permissions[0], permissions[0]],
        ["data_product_execute_access_request.delete"],
        ["request_data_product_access.prepare"],
    ):
        with pytest.raises(ValidationError):
            AgentConfiguration(
                name="Synthetic",
                description="Exact grants",
                domain_id=1,
                permissions=invalid,
            )


@pytest.mark.parametrize("old", RETIRED_NAMES)
def test_retired_analysis_names_are_not_replayed(old):
    # Saved analysis selectors must identify a supported current calculation exactly.
    with pytest.raises(HTTPException):
        composition._analysis_contract(old)


def test_current_lineage_call_uses_one_checked_execution_path(mcp_client, monkeypatch):
    # A current tool invokes its checked operation once and retains its typed payload.
    from tests.agent.test_lineage_tools import graph

    execute = AsyncMock(return_value=graph())
    monkeypatch.setattr(runtime, "_execute", execute)
    result = call(mcp_client, "data_asset_get_lineage", {"asset_id": 1})
    assert not result.get("isError")
    execute.assert_awaited_once()
    assert execute.call_args.args[0] == "data_asset_get_lineage"


def test_current_invalid_input_is_sanitized(mcp_client, monkeypatch):
    # Removing aliases cannot weaken rejection or disclosure controls on current tools.
    execute = AsyncMock()
    monkeypatch.setattr(runtime, "_execute", execute)
    result = call(
        mcp_client, "data_asset_get", {"asset_id": "sensitive-invalid-marker"}
    )
    assert result["isError"] and "invalid" in result["content"][0]["text"]
    assert "sensitive-invalid-marker" not in json.dumps(result)
    execute.assert_not_awaited()
