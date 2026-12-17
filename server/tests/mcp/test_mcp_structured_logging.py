"""Exercise rendered tool receipts through Marketplace's live MCP session manager."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from threading import Barrier

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import OperationalError
from structlog.contextvars import get_contextvars

from app.core.logging import configure_logging
from app.mcp import service
from tests.mcp.test_http_origin import mounted_client as mounted_client
from tests.mcp.test_mcp_contract_audit import response_body
from tests.mcp.test_protocol_dispatch import negotiate


def test_mounted_mcp_tool_receipts(mounted_client, monkeypatch, capfd):
    # Use an actual session including initialization, discovery and concurrent tools/call messages.
    monkeypatch.setenv("ENV", "PRODUCTION")
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "true")
    configure_logging()
    negotiate(mounted_client, "2025-03-26")
    monkeypatch.setattr(service, "agent_tool_grants", lambda _: None)
    monkeypatch.setattr(service, "agent_tool_lookup", lambda *a, **k: k["registered"])
    monkeypatch.setattr(service, "catalog_relationship_grants", lambda *a: set())
    tools = response_body(
        mounted_client.post(
            "/mcp/", json={"jsonrpc": "2.0", "id": 5, "method": "tools/list"}
        )
    )["result"]["tools"]
    assert any(tool["name"] == "source_system_get" for tool in tools)
    overlap = Barrier(2)

    def execute(*args, **kwargs):
        # Services run in AnyIO threads with the current invocation context.
        context = get_contextvars()
        authorization = args[2]
        if authorization == "Bearer private-denied":
            raise HTTPException(401, "private-denial-detail")
        if authorization == "Bearer private-failed":
            raise OperationalError(
                "SELECT private-statement",
                ["private-bind"],
                RuntimeError("private-driver"),
            )
        overlap.wait(timeout=5)
        from app.mcp.schemas import SourceSystemSearchItem

        return SourceSystemSearchItem(
            id=3,
            code="source",
            name="private-returned-name",
            source_type="postgresql",
            description=None,
            environment=None,
            is_active=True,
            application_owner=None,
            asset_count=0,
            created_at=datetime(2026, 1, 1),
            updated_at=datetime(2026, 1, 1),
            url=f"/{context['correlation_id']}/{context['mcp_invocation_id']}",
        )

    monkeypatch.setattr(service, "run_authenticated", execute)

    def call(number, label, tool="source_system_get", source: int | str = 3):
        # Use an untrusted client ID to prove that the scope owns correlation.
        response = mounted_client.post(
            "/mcp/",
            headers={
                "Authorization": f"Bearer private-{label}",
                "X-Request-ID": "f" * 32,
            },
            json={
                "jsonrpc": "2.0",
                "id": number,
                "method": "tools/call",
                "params": {
                    "name": tool,
                    "arguments": {"input": {"source_system_id": source}},
                },
            },
        )
        body = response_body(response)
        return response.headers["X-Request-ID"], body.get("result", body)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = list(pool.map(lambda n: call(n, str(n)), (10, 11)))
    denied = call(12, "denied")
    failed = call(13, "failed")
    bad = call(14, "bad", source="private-invalid-argument")
    unknown = call(15, "unknown", tool="private-unknown-tool")
    for _, result in (denied, failed, bad):
        assert result["isError"] is True
    assert unknown[1]["error"]["code"] == -32602
    captured = capfd.readouterr()
    assert "private-" not in captured.out + captured.err
    rows = [json.loads(line) for line in captured.out.splitlines()]
    receipts = [row for row in rows if row["event"].startswith("mcp.tool_")]
    assert len(receipts) == 6
    by_id = {row["correlation_id"]: row for row in receipts}
    assert len(by_id) == 6 and "f" * 32 not in by_id
    assert len({row["mcp_invocation_id"] for row in receipts}) == 6
    for correlation, result in (first, second):
        receipt = by_id[correlation]
        assert receipt["event"] == "mcp.tool_completed"
        assert (
            result["structuredContent"]["url"]
            == f"/{correlation}/{receipt['mcp_invocation_id']}"
        )
    assert by_id[denied[0]]["reason_code"] == "authentication_required"
    assert by_id[bad[0]]["reason_code"] == "invalid_arguments"
    assert by_id[unknown[0]]["reason_code"] == "unknown_tool"
    assert "tool_name" not in by_id[unknown[0]]
    owner = by_id[failed[0]]
    assert owner["event"] == "mcp.tool_failed"
    assert owner["error_type"] == "OperationalError"
    assert (
        owner["mcp_receipt_id"]
        == json.loads(failed[1]["content"][0]["text"])["correlation_id"]
    )
    assert owner["exception_chain"][0]["type"] == "OperationalError"
    assert sum("exception_chain" in row for row in rows) == 1
    for row in receipts:
        assert row["duration_ms"] >= 0
        if row["correlation_id"] != unknown[0]:
            assert row["tool_name"] == "source_system_get"
    if path := os.getenv("MCP_LOG_EXAMPLES_PATH"):
        Path(path).write_text("".join(json.dumps(row) + "\n" for row in receipts))


def test_mcp_error_result_and_cancellation_restore_context(caplog):
    # SDK ToolResult errors can return normally, while cancellation still propagates.
    import asyncio
    import logging

    from fastmcp import FastMCP
    from fastmcp.exceptions import ToolError
    from fastmcp.tools import ToolResult
    from structlog.contextvars import bound_contextvars

    from app.mcp.transport import SafeToolValidation

    configure_logging()
    server = FastMCP("controlled", middleware=[SafeToolValidation()])

    @server.tool
    async def controlled(mode: str) -> ToolResult:
        if mode == "cancel":
            raise asyncio.CancelledError
        if mode == "bug":
            raise RuntimeError("private-sdk-exception")
        return ToolResult(content="private-result", is_error=True)

    async def invoke():
        # The execution context must be restored after both outcomes.
        with bound_contextvars(correlation_id="a" * 32), caplog.at_level(logging.INFO):
            assert (await server.call_tool("controlled", {"mode": "error"})).is_error
            with pytest.raises(asyncio.CancelledError):
                await server.call_tool("controlled", {"mode": "cancel"})
            assert get_contextvars() == {"correlation_id": "a" * 32}
            with pytest.raises(ToolError):
                await server.call_tool("controlled", {"mode": "bug"})
            assert get_contextvars() == {"correlation_id": "a" * 32}

    asyncio.run(invoke())
    events = [
        record.msg["event"]
        for record in caplog.records
        if isinstance(record.msg, dict) and "event" in record.msg
    ]
    assert events == ["mcp.tool_rejected", "mcp.tool_interrupted", "mcp.tool_failed"]
    assert "private-sdk-exception" not in caplog.text
    assert (
        sum(
            "mcp_trace" in record.msg
            for record in caplog.records
            if isinstance(record.msg, dict)
        )
        == 1
    )
