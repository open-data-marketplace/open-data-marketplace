"""Asset tool contracts keep search scopes, per-Asset details and citations bounded."""

import asyncio
import json
from datetime import datetime
from unittest.mock import MagicMock

import pytest
from agents.tool_context import ToolContext
from fastapi import HTTPException
from fastmcp.exceptions import ToolError
from fastmcp.tools import FunctionTool
from pydantic import ValidationError
from starlette.requests import Request

from app.agent import tools as agent_tools
from app.agent.schemas import ChatSource
from app.assets.schemas import AssetOwnership, AssetTypeSummary
from app.mcp import service, tools
from app.mcp.config import settings
from app.mcp.schemas import (
    AssetSearchItem,
    GetAssetProjectionInput,
    PaginationMetadata,
    SearchAssetsInput,
    SearchAssetsResponse,
)
from tests.agent.test_agent import state


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"asset_type": "table"},
        {"asset_name": "  "},
        {"source_system_name": "\t"},
        {"data_product_name": ""},
        {"source_system_id": 0},
        {"data_product_id": -1},
        {"asset_name": "accounts", "offset": -1},
        {"asset_name": "accounts", "limit": 0},
        {"asset_name": "accounts", "limit": settings.max_search_limit + 1},
        {"asset_name": "a" * (settings.max_query_length + 1)},
        {"asset_name": "accounts", "user_id": 8},
    ],
)
def test_invalid_asset_search_cannot_bypass_scope_or_bounds(data):
    # A model must supply a real selector and cannot claim identity or request unbounded results.
    with pytest.raises(ValidationError):
        SearchAssetsInput.model_validate(data)


def response():
    # Two records with different definitions detect accidental cross-record context copying.
    return SearchAssetsResponse(
        items=[
            AssetSearchItem(
                id=identifier,
                name=f"asset-{identifier}",
                display_name=None,
                definition=f"Definition {identifier}",
                external_qualified_name=None,
                asset_type=AssetTypeSummary(
                    id=1, code="table", name="Table", icon=None
                ),
                status="active",
                source_system=None,
                data_product=None,
                data_owner_id=None,
                ownership=AssetOwnership(),
                lineage_levels=["table", "column"],
                created_at=datetime(2026, 10, 21),
                updated_at=datetime(2026, 10, 21),
                url=f"#assets/{identifier}",
            )
            for identifier in (11, 12)
        ],
        pagination=PaginationMetadata(
            offset=0, limit=2, returned=2, total=3, has_more=True
        ),
        filters_applied={"asset_name": "asset"},
    )


def sources():
    # Only authoritative source records may become citations in the agent response.
    return [
        ChatSource(
            entity_type="data_asset",
            entity_id=item.id,
            name=item.name,
            description=item.definition,
            status=item.status,
            url=item.url,
        )
        for item in response().items
    ]


def test_asset_search_trims_names_and_keeps_all_supplied_filters():
    # ID/name combinations intentionally intersect rather than giving either one silent priority.
    data = SearchAssetsInput(
        asset_name="  accounts ",
        source_system_name=" CRM  ",
        source_system_id=2,
        data_product_name=" Customer ",
        data_product_id=3,
    )
    assert data.asset_name == "accounts" and data.source_system_name == "CRM"
    assert data.data_product_name == "Customer" and data.data_product_id == 3


@pytest.mark.parametrize(
    "expansion",
    [
        None,
        {"version": "unknown"},
        {"limit": 0},
        {"limit": 51},
        {"offset": -1},
        {"offset": 2**31},
        {"owner_override": 1},
    ],
)
def test_asset_relationship_page_rejects_unbounded_or_unknown_controls(expansion):
    # Search and direct-read callers cannot evade the same opt-in SQL/page boundary.
    for model, selector in (
        (SearchAssetsInput, {"asset_name": "accounts"}),
        (GetAssetProjectionInput, {"asset_id": 1}),
    ):
        with pytest.raises(ValidationError):
            model.model_validate(selector | {"product_relationships": expansion})


def test_mcp_asset_search_uses_authenticated_boundary_and_safe_schema(monkeypatch):
    # The registration advertises a read and hides request identity from external tool inputs.
    tool = asyncio.run(tools.mcp.get_tools())["data_asset_search"]
    assert isinstance(tool, FunctionTool)
    assert tool.annotations is not None and tool.annotations.read_only_hint is True
    assert set(tool.parameters["properties"]) == {"input"}
    db, actor = MagicMock(), MagicMock()
    search = MagicMock(return_value=response())
    monkeypatch.setattr(service, "search_assets", search)
    monkeypatch.setattr(
        service,
        "run_authenticated",
        lambda _cookie, operation, *_authorization, **_context: operation(db, actor),
    )
    data = SearchAssetsInput(asset_name="accounts")
    actual = asyncio.run(tool.fn(data, Request({"type": "http", "headers": []})))
    assert actual == response()
    search.assert_called_once_with(data, db, actor)
    search.side_effect = HTTPException(500, "private database details")
    with pytest.raises(ToolError) as failed:
        asyncio.run(tool.fn(data, Request({"type": "http", "headers": []})))
    assert "private database details" not in str(failed.value)


def test_native_asset_search_preserves_per_asset_details_and_pagination(monkeypatch):
    # Each delivered citation keeps its own governance detail, with honest page boundaries.
    async def scenario():
        ctx = state()
        search = MagicMock(return_value=(sources(), response()))
        monkeypatch.setattr(agent_tools, "asset_search", search)
        tool = next(
            tool
            for tool in agent_tools.tool_registry()
            if tool.name == "data_asset_search"
        )
        args = json.dumps(
            {"input": {"asset_name": "asset", "limit": settings.max_search_limit}}
        )
        actual = json.loads(
            await tool.on_invoke_tool(
                ToolContext(
                    ctx, tool_name=tool.name, tool_call_id="search", tool_arguments=args
                ),
                args,
            )
        )
        assert actual["records"][0]["details"]["definition"] == "Definition 11"
        assert actual["records"][1]["details"]["definition"] == "Definition 12"
        assert actual["metadata"]["pagination"]["has_more"] is True
        assert actual["metadata"]["filters_applied"] == {"asset_name": "asset"}
        assert search.call_args.args[0].limit == ctx.settings.retrieval_limit
        assert set(ctx.sources) == {"data_asset:11", "data_asset:12"}

    asyncio.run(scenario())


def test_native_context_limit_never_registers_omitted_asset_details(monkeypatch):
    # Oversized definitions are not delivered or registered while the truncation signal remains visible.
    async def scenario():
        ctx = state(max_context_characters=1000)
        result = response()
        result.items[0].definition = "Long metadata " * 1000
        monkeypatch.setattr(agent_tools, "asset_search", lambda *_: (sources(), result))
        tool = next(
            tool
            for tool in agent_tools.tool_registry()
            if tool.name == "data_asset_search"
        )
        args = json.dumps({"input": {"asset_name": "asset"}})
        actual = json.loads(
            await tool.on_invoke_tool(
                ToolContext(
                    ctx, tool_name=tool.name, tool_call_id="search", tool_arguments=args
                ),
                args,
            )
        )
        assert actual["context_limit_reached"] is True
        assert actual["records"] == [] and not ctx.sources
        assert actual["metadata"]["pagination"]["total"] == 3

    asyncio.run(scenario())
