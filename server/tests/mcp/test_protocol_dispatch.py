"""Verify protocol lookup errors and safe registered-tool execution failures."""

import asyncio
import json
from contextlib import contextmanager
from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from fastmcp import Client, FastMCP
from fastmcp.exceptions import NotFoundError
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools import ToolResult
from mcp.shared.exceptions import MCPError
from mcp.types import CallToolRequestParams
from sqlalchemy import select

from app.core.database.session import engine
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token
from app.external_agents.model import (
    AgentInvocation,
    ExternalAgent,
    ExternalAgentToken,
)
from app.mcp import runtime, service
from tests.mcp.test_http_origin import ORIGIN
from tests.mcp.test_http_origin import mounted_client as mounted_client
from tests.mcp.test_mcp_contract_audit import VALID_INPUTS, response_body
from tests.mcp.test_search_pool_postgresql import world as world

PROTOCOLS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")


def negotiate(client: TestClient, version: str) -> None:
    # Assert actual negotiation; a requested header alone does not establish a protocol version.
    initialized = client.post(
        "/mcp/",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": version,
                "capabilities": {},
                "clientInfo": {"name": "protocol-regression", "version": "1"},
            },
        },
        headers={"Origin": ORIGIN},
    )
    assert response_body(initialized)["result"]["protocolVersion"] == version
    client.headers["Mcp-Session-Id"] = initialized.headers["Mcp-Session-Id"]
    client.headers["MCP-Protocol-Version"] = version
    client.post(
        "/mcp/",
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
    )


def dispatch(client: TestClient, name: str, arguments: dict | None = None) -> dict:
    # Keep the JSON-RPC envelope: extracting only result would hide the defect.
    return response_body(
        client.post(
            "/mcp/",
            json={
                "jsonrpc": "2.0",
                "id": 22,
                "method": "tools/call",
                "params": {
                    "name": name,
                    "arguments": arguments if arguments is not None else {},
                },
            },
        )
    )


@pytest.mark.parametrize("version", PROTOCOLS)
def test_unknown_tool_uses_protocol_error_channel(mounted_client, monkeypatch, version):
    # An unknown name is a protocol failure without reflecting the name or rejected arguments.
    negotiate(mounted_client, version)
    execution = MagicMock()
    monkeypatch.setattr(service, "run_authenticated", execution)
    monkeypatch.setattr(service, "authenticate_independent_read", execution)
    response = dispatch(
        mounted_client,
        "not_a_marketplace_tool",
        {"input": {"credential": "SECRET-CREDENTIAL"}},
    )
    assert response == {
        "jsonrpc": "2.0",
        "id": 22,
        "error": {"code": -32602, "message": "Tool not found or not available."},
    }
    execution.assert_not_called()
    assert "SECRET-CREDENTIAL" not in json.dumps(response)


@pytest.mark.parametrize("version", PROTOCOLS)
@pytest.mark.parametrize("status", [401, 403, 404, 422, 503])
def test_registered_tools_keep_safe_execution_errors(
    mounted_client, monkeypatch, version, status
):
    # Changing unknown-tool signaling must not turn domain/authentication failures into protocol errors.
    negotiate(mounted_client, version)
    execution = MagicMock(side_effect=HTTPException(status, "SECRET-DOMAIN-DETAIL"))
    monkeypatch.setattr(service, "run_authenticated", execution)
    canonical = "data_product_get"
    response = dispatch(mounted_client, canonical, {"input": VALID_INPUTS[canonical]})
    assert "error" not in response
    assert response["result"]["isError"] is True
    assert "SECRET" not in json.dumps(response)
    assert execution.call_args.kwargs["tool_name"] == canonical
    execution.assert_called()


@pytest.mark.parametrize("version", PROTOCOLS)
def test_registered_invalid_arguments_remain_sanitized_execution_errors(
    mounted_client, monkeypatch, version
):
    # Typed argument rejection remains distinct from an unknown name and cannot execute the operation.
    negotiate(mounted_client, version)
    execution = MagicMock()
    monkeypatch.setattr(service, "run_authenticated", execution)
    response = dispatch(
        mounted_client,
        "data_product_get",
        {"input": {"data_product_id": "SECRET-INVALID-ID"}},
    )
    assert "error" not in response
    assert response["result"]["isError"] is True
    assert (
        json.loads(response["result"]["content"][0]["text"])["code"] == "invalid_input"
    )
    assert "SECRET" not in json.dumps(response)
    execution.assert_not_called()


def test_in_process_protocol_and_direct_python_unknown_lookup():
    # In-memory clients share the protocol contract; raw adapter lookup keeps its Python exception.
    async def scenario():
        async with Client(runtime.mcp) as client:
            with pytest.raises(MCPError) as error:
                await client.call_tool_mcp("not_a_marketplace_tool", {})
            assert error.value.code == -32602
            assert error.value.message == "Tool not found or not available."
        with pytest.raises(NotFoundError):
            await runtime.mcp.call_tool("not_a_marketplace_tool", {})

    asyncio.run(scenario())


def test_tool_middleware_preserves_explicit_protocol_error():
    # Explicit middleware errors reach the client through the protocol error channel.
    class RejectCall(Middleware):
        async def on_call_tool(
            self,
            context: MiddlewareContext[CallToolRequestParams],
            call_next: CallNext[CallToolRequestParams, ToolResult],
        ) -> ToolResult:
            raise MCPError(-32602, "Controlled protocol error")

    async def scenario():
        probe = FastMCP("converter-characterization", middleware=[RejectCall()])
        async with Client(probe) as client:
            with pytest.raises(MCPError, match="Controlled protocol error") as error:
                await client.call_tool_mcp("not_a_tool", {})
        assert error.value.code == -32602

    asyncio.run(scenario())


@pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL *_test database",
)
def test_real_mounted_lookup_grants_revocation_and_receipts(mounted_client, world):
    # Live authority controls lookup, execution and required receipts on an already-open session.
    negotiate(mounted_client, PROTOCOLS[-1])
    mounted_client.headers["Origin"] = ORIGIN
    arguments = {"input": {"use_case_id": world.item_id}}
    mounted_client.cookies.set(SESSION_COOKIE, create_session_token(world.human_id))
    human = dispatch(mounted_client, "use_case_get", arguments)
    assert not human["result"].get("isError")
    assert human["result"]["structuredContent"]["id"] == world.item_id
    mounted_client.cookies.clear()
    mounted_client.headers["Authorization"] = world.request("agent").headers[
        "authorization"
    ]
    with world.sessions.begin() as db:
        db.get_one(ExternalAgent, world.agent_id).permissions = ["use_case_get"]
    granted = dispatch(mounted_client, "use_case_get", arguments)
    assert (
        granted["result"]["structuredContent"] == human["result"]["structuredContent"]
    )
    listed = response_body(
        mounted_client.post(
            "/mcp/", json={"jsonrpc": "2.0", "id": 23, "method": "tools/list"}
        )
    )
    assert [tool["name"] for tool in listed["result"]["tools"]] == ["use_case_get"]
    hidden = dispatch(
        mounted_client, "data_asset_get", {"input": {"asset_id": 2**31 - 1}}
    )
    unknown = dispatch(mounted_client, "not_a_marketplace_tool")
    assert hidden == unknown
    assert hidden["error"] == {
        "code": -32602,
        "message": "Tool not found or not available.",
    }
    # Malformed hidden arguments cannot reveal a registered schema before the grant decision.
    assert dispatch(mounted_client, "data_asset_get", {"SECRET": "SECRET"}) == unknown
    with world.sessions.begin() as db:
        db.get_one(ExternalAgent, world.agent_id).permissions = []
    revoked_grant = dispatch(mounted_client, "use_case_get", arguments)
    assert revoked_grant == unknown
    with world.sessions.begin() as db:
        db.get_one(ExternalAgentToken, world.token_id).revoked_at = datetime.now(
            UTC
        ).replace(tzinfo=None)
    revoked_credential = dispatch(mounted_client, "use_case_get", arguments)
    assert (
        json.loads(revoked_credential["result"]["content"][0]["text"])["code"]
        == "authentication_required"
    )
    with world.sessions() as db:
        receipts = list(
            db.scalars(select(AgentInvocation).order_by(AgentInvocation.id))
        )
        assert [(row.tool_name, row.status_code) for row in receipts] == [
            ("use_case_get", 200),
            ("use_case_get", 200),
            ("data_asset_get", 403),
            ("unknown", 404),
            ("data_asset_get", 403),
            ("use_case_get", 403),
        ]
        assert receipts[0].caller_kind == "user"
        assert receipts[0].username == "m02-human"
        assert all(
            row.caller_kind == "agent"
            and row.agent_id == world.agent_id
            and row.credential_id == world.token_id
            and row.username is None
            for row in receipts[1:]
        )


@pytest.mark.parametrize("name", ["data_asset_get", "SECRET-UNKNOWN"])
@pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL *_test database",
)
def test_lookup_receipt_failure_is_safe_and_does_not_execute(
    mounted_client, world, monkeypatch, name
):
    # Neither a hidden nor unknown name may bypass a required receipt during an audit outage.
    @contextmanager
    def broken_receipt(*args, **kwargs):
        raise RuntimeError("SECRET-AUDIT-DETAIL")
        yield

    monkeypatch.setattr(service, "invocation_log", broken_receipt)
    execute = MagicMock()
    monkeypatch.setattr(service, "run_authenticated", execute)
    mounted_client.headers["Authorization"] = world.request("agent").headers[
        "authorization"
    ]
    negotiate(mounted_client, PROTOCOLS[-1])
    response = dispatch(mounted_client, name, {"SECRET": "SECRET"})
    assert "error" not in response
    assert response["result"]["isError"] is True
    problem = json.loads(response["result"]["content"][0]["text"])
    assert problem["code"] == "unavailable" and problem["retryable"] is True
    assert problem["correlation_id"]
    assert "SECRET" not in json.dumps(response)
    execute.assert_not_called()
