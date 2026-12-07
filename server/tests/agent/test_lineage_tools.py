"""Lineage adapters retain graph meaning, identity and agent citation limits."""

import asyncio
import json
from collections.abc import Awaitable
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from agents.tool_context import ToolContext
from fastapi import HTTPException
from fastmcp.tools import FunctionTool
from pydantic import ValidationError
from starlette.requests import Request

from app.agent import service as agent_service
from app.agent import tools as agent_tools
from app.agent.schemas import ChatSource
from app.assets.lineage_schemas import LineageGraphResponse
from app.mcp import service, tools
from app.mcp.schemas import GetLineageInput
from tests.agent.test_agent import state


def run[Result](awaitable: Awaitable[Result]) -> Result:
    # The SDK accepts general awaitables; asyncio runs an owning coroutine.
    async def execute() -> Result:
        return await awaitable

    return asyncio.run(execute())


def graph(*, empty=False, truncated=False):
    # An upstream traversal still records edges from contributing source to consumer.
    asset_type = {"id": 1, "code": "table", "name": "Table", "icon": None}
    return LineageGraphResponse.model_validate(
        {
            "root_asset_id": 2,
            "root_asset_type": "table",
            "root_asset": {
                "id": 2,
                "name": "Consumer",
                "display_name": None,
                "asset_type": asset_type,
                "external_qualified_name": None,
            },
            "level": "table",
            "direction": "upstream",
            "depth": 2,
            "nodes": []
            if empty
            else [
                {
                    "id": 1,
                    "name": "Source",
                    "display_name": None,
                    "asset_type": asset_type,
                    "status": "active",
                    "source_system": None,
                    "external_qualified_name": None,
                    "catalog": None,
                    "schema_context": None,
                    "table": None,
                    "distance": 1,
                    "direction": "upstream",
                }
            ],
            "edges": []
            if empty
            else [
                {
                    "id": 3,
                    "source_asset_id": 1,
                    "target_asset_id": 2,
                    "metadata": {"description": "Recorded dependency"},
                }
            ],
            "truncated": truncated,
        }
    )


def asset_source(identifier):
    # Source cards point only at actual technical Asset routes.
    return ChatSource(
        entity_type="data_asset",
        entity_id=identifier,
        name="Consumer" if identifier == 2 else "Source",
        status="active",
        description="",
        url=f"#assets/{identifier}",
    )


@pytest.mark.parametrize(
    "fields",
    [
        {"asset_id": 0},
        {"asset_id": 2**31},
        {"asset_id": 1, "depth": 0},
        {"asset_id": 1, "depth": 6},
        {"asset_id": 1, "direction": "incoming"},
        {"asset_id": 1, "level": "schema"},
        {"asset_id": 1, "user_id": 7},
    ],
)
def test_lineage_rejects_invalid_requests(fields):
    # Both interfaces share the same bounds and never accept model-supplied identity.
    with pytest.raises(ValidationError):
        GetLineageInput.model_validate(fields)


@pytest.mark.parametrize("empty,truncated", [(False, True), (True, False)])
def test_mcp_preserves_graph_and_authenticated_execution(monkeypatch, empty, truncated):
    # The MCP wrapper uses the signed session path and the existing lineage service.
    expected = graph(empty=empty, truncated=truncated)
    reader = MagicMock(return_value=expected)
    monkeypatch.setattr(service.lineage_service, "read_lineage", reader)
    actor, db = MagicMock(), MagicMock()
    authenticated = MagicMock(
        side_effect=lambda cookie, operation, _authorization=None, **_context: (
            operation(db, actor)
        )
    )
    monkeypatch.setattr(service, "run_authenticated", authenticated)
    request = Request(
        {"type": "http", "headers": [(b"cookie", b"marketplace_session=test")]}
    )
    tool = run(tools.mcp.get_tools())["data_asset_get_lineage"]
    assert isinstance(tool, FunctionTool)
    data = GetLineageInput(asset_id=2, direction="upstream")
    actual = run(tool.fn(data, request))
    assert actual == expected
    assert authenticated.call_args.args[0] == "test"
    reader.assert_called_once_with(2, db, direction="upstream", depth=2, level="table")
    assert tool.annotations is not None and tool.annotations.read_only_hint


@pytest.mark.parametrize("status", [401, 404, 422, 500])
def test_mcp_lineage_sanitizes_errors(monkeypatch, status):
    # Provider/database details cannot leak through failed tool execution.
    from fastmcp.exceptions import ToolError

    monkeypatch.setattr(
        service,
        "run_authenticated",
        MagicMock(side_effect=HTTPException(status, "private database detail")),
    )
    tool = run(tools.mcp.get_tools())["data_asset_get_lineage"]
    assert isinstance(tool, FunctionTool)
    with pytest.raises(ToolError) as error:
        run(
            tool.fn(
                GetLineageInput(asset_id=2), Request({"type": "http", "headers": []})
            )
        )
    assert "private database detail" not in str(error.value)


@pytest.mark.parametrize("empty,truncated", [(False, True), (True, False)])
def test_agent_lineage_delivers_citable_graph(monkeypatch, empty, truncated):
    # The native SDK tool delivers the same facts with supported source citations.
    expected = graph(empty=empty, truncated=truncated)
    sources = [asset_source(2)] if empty else [asset_source(2), asset_source(1)]
    loader = MagicMock(return_value=(sources, expected))
    monkeypatch.setattr(agent_tools, "lineage", loader)
    ctx = state()
    tool = next(
        tool
        for tool in agent_tools.tool_registry()
        if tool.name == "data_asset_get_lineage"
    )
    args = json.dumps(
        {"asset_id": 2, "direction": "upstream", "depth": 2, "level": "table"}
    )
    result = json.loads(
        run(
            tool.on_invoke_tool(
                ToolContext(
                    ctx,
                    tool_name=tool.name,
                    tool_call_id="lineage",
                    tool_arguments=args,
                ),
                args,
            )
        )
    )
    assert result["lineage"] == expected.model_dump(mode="json")
    assert result["records"][0]["source"] == "data_asset:2"
    assert agent_service.validate_answer("Recorded dependency [data_asset:2]", ctx)
    with pytest.raises(ValueError, match="citations"):
        agent_service.validate_answer("Invented dependency [data_asset:999]", ctx)
    assert ctx.calls == 1


def test_agent_does_not_deliver_graph_without_its_sources(monkeypatch):
    # A graph exceeding the shared context budget remains unavailable, not empty.
    monkeypatch.setattr(agent_tools, "lineage", lambda *_: ([asset_source(2)], graph()))
    ctx = state(max_context_characters=1000)
    ctx.used_characters = 900
    tool = next(
        tool
        for tool in agent_tools.tool_registry()
        if tool.name == "data_asset_get_lineage"
    )
    args = json.dumps(
        {"asset_id": 2, "direction": "upstream", "depth": 2, "level": "table"}
    )
    result = json.loads(
        run(
            tool.on_invoke_tool(
                ToolContext(
                    ctx,
                    tool_name=tool.name,
                    tool_call_id="lineage",
                    tool_arguments=args,
                ),
                args,
            )
        )
    )
    assert result["error"] == "lineage_context_limit"
    assert ctx.degraded and not ctx.sources
    assert ctx.used_characters == 900


def test_asset_sources_revalidate_identity_and_omit_deleted_assets(monkeypatch):
    # Restored conversations cannot retain source cards for deleted Assets.
    db = MagicMock()
    factory = MagicMock()
    factory.return_value.__enter__.return_value = db
    monkeypatch.setattr(agent_tools, "SessionLocal", factory)
    repository = MagicMock()
    monkeypatch.setattr(agent_tools, "repository", lambda: repository)
    monkeypatch.setattr(
        service.asset_service,
        "read_asset",
        MagicMock(
            side_effect=[
                SimpleNamespace(
                    id=2,
                    name="Consumer",
                    display_name=None,
                    description=None,
                    status="active",
                ),
                HTTPException(404, "Asset not found"),
            ]
        ),
    )
    principal = state().principal
    assert agent_tools.load_sources(
        [("data_asset", 2), ("data_asset", 99)], principal
    ) == [asset_source(2)]
    repository.actor.assert_called_once_with(db, principal)
    repository.load.assert_not_called()


def test_real_sdk_streams_lineage_with_asset_citations(monkeypatch):
    # A real SDK turn invokes the registry and completes with revalidated Asset sources.
    from tests.agent.test_agent import message, setup_run
    from tests.agent_fakes import ScriptedModel

    async def scenario():
        ctx, turn = state(), message()
        writes = setup_run(monkeypatch, ctx, turn)
        sources = [asset_source(2), asset_source(1)]
        monkeypatch.setattr(agent_tools, "lineage", lambda *_: (sources, graph()))
        monkeypatch.setattr(agent_service, "load_sources", lambda *_: sources)
        model = ScriptedModel(
            [
                (
                    "data_asset_get_lineage",
                    {
                        "asset_id": 2,
                        "direction": "upstream",
                        "depth": 2,
                        "level": "table",
                    },
                ),
                (
                    "answer",
                    "Source contributes to Consumer [data_asset:1] [data_asset:2].",
                ),
            ]
        )
        events = [
            event async for event in agent_service.stream_message(ctx, turn, model)
        ]
        assert events[-1].type == "message_completed", events
        assert events[-1].sources == sources
        assert writes[0].status == "completed"
        assert "source_asset_id" in str(model.inputs[-1])

    run(scenario())
