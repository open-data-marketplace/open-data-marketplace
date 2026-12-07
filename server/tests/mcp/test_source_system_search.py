"""Source system tool contracts keep ownership discovery bounded and citable."""

import asyncio
import json
from datetime import datetime
from unittest.mock import MagicMock

import pytest
from agents.tool_context import ToolContext
from fastmcp.tools import FunctionTool
from pydantic import ValidationError
from starlette.requests import Request

from app.agent import tools as agent_tools
from app.agent.schemas import ChatSource
from app.mcp import service, tools
from app.mcp.config import settings
from app.mcp.schemas import (
    OwnerSummary,
    PaginationMetadata,
    SearchSourceSystemsInput,
    SearchSourceSystemsResponse,
    SourceSystemSearchItem,
)
from tests.agent.test_agent import state


@pytest.mark.parametrize(
    "data",
    [
        {},
        {"source_system_name": " "},
        {"application_owner_name": ""},
        {"source_system_name": "a" * (settings.max_query_length + 1)},
        {"source_system_name": "CRM", "limit": 0},
        {"source_system_name": "CRM", "limit": settings.max_search_limit + 1},
        {"source_system_name": "CRM", "offset": -1},
        {"source_system_name": "CRM", "user_id": 3},
    ],
)
def test_source_search_requires_bounded_selectors(data):
    # Models cannot claim an identity or issue unscoped catalogue scans.
    with pytest.raises(ValidationError):
        SearchSourceSystemsInput.model_validate(data)


def response():
    # Distinct owners and descriptions detect accidental cross-record context reuse.
    return SearchSourceSystemsResponse(
        items=[
            SourceSystemSearchItem(
                id=i,
                code=f"crm-{i}",
                name=f"CRM {i}",
                source_type="test",
                description=f"Definition {i}",
                environment="test",
                is_active=True,
                application_owner=OwnerSummary(user_id=i, display_name=f"Owner {i}"),
                asset_count=i,
                created_at=datetime(2026, 10, 21),
                updated_at=datetime(2026, 10, 21),
                url=f"#source-systems/{i}",
            )
            for i in (11, 12)
        ],
        pagination=PaginationMetadata(
            offset=0, limit=2, returned=2, total=3, has_more=True
        ),
        filters_applied={"source_system_name": "CRM"},
    )


def test_mcp_source_search_uses_authenticated_read_boundary(monkeypatch):
    # Authentication stays server-owned and the MCP registry advertises safe read semantics.
    tool = asyncio.run(tools.mcp.get_tools())["source_system_search"]
    assert isinstance(tool, FunctionTool)
    assert tool.annotations and tool.annotations.read_only_hint
    assert set(tool.parameters["properties"]) == {"input"}
    db, actor = MagicMock(), MagicMock()
    search = MagicMock(return_value=response())
    monkeypatch.setattr(service, "search_source_systems", search)
    monkeypatch.setattr(
        service,
        "run_authenticated",
        lambda _cookie, operation, *_auth, **_context: operation(db, actor),
    )
    data = SearchSourceSystemsInput(
        source_system_name=" CRM ", application_owner_name=" Owner "
    )
    assert data.source_system_name == "CRM" and data.application_owner_name == "Owner"
    assert (
        asyncio.run(tool.fn(data, Request({"type": "http", "headers": []})))
        == response()
    )
    search.assert_called_once_with(data, db, actor)


@pytest.mark.parametrize("budget", [20000, 1000])
def test_native_source_search_citations_details_pagination_and_limits(
    monkeypatch, budget
):
    # Only delivered Source systems become clickable evidence under shared conversation budgets.
    async def scenario():
        ctx = state(max_context_characters=budget)
        result = response()
        if budget == 1000:
            result.items[0].description = "Large metadata " * 1000
            result.items[1].description = "Large metadata " * 1000
        sources = [
            ChatSource(
                entity_type="source_system",
                entity_id=item.id,
                name=item.name,
                description=item.description,
                status="active",
                url=item.url,
            )
            for item in result.items
        ]
        search = MagicMock(return_value=(sources, result))
        monkeypatch.setattr(agent_tools, "source_system_search", search)
        tool = next(
            tool
            for tool in agent_tools.tool_registry()
            if tool.name == "source_system_search"
        )
        args = json.dumps(
            {"input": {"source_system_name": "CRM", "limit": settings.max_search_limit}}
        )
        actual = json.loads(
            await tool.on_invoke_tool(
                ToolContext(
                    ctx, tool_name=tool.name, tool_call_id="search", tool_arguments=args
                ),
                args,
            )
        )
        assert search.call_args.args[0].limit == ctx.settings.retrieval_limit
        assert actual["metadata"]["pagination"]["has_more"]
        if budget == 1000:
            assert actual["context_limit_reached"] and not ctx.sources
        else:
            assert (
                actual["records"][0]["details"]["application_owner"]["display_name"]
                == "Owner 11"
            )
            assert actual["records"][1]["details"]["description"] == "Definition 12"
            assert set(ctx.sources) == {"source_system:11", "source_system:12"}

    asyncio.run(scenario())
