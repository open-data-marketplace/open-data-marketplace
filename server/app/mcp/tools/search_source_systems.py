"""Marketplace MCP adapter for source_system_search."""

from starlette.requests import Request

from app.mcp import (
    runtime,
    service,
)
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.schemas import (
    SearchSourceSystemsInput,
    SearchSourceSystemsResponse,
)
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def search_source_systems(
    input: SearchSourceSystemsInput, request: Request = _HTTP_REQUEST
) -> SearchSourceSystemsResponse:
    """Find Source systems by source_system_name or application_owner_name (full name or username). Literal substring filters intersect; duplicate owner names may match multiple systems. Returns IDs, descriptions, Application owners, state and Asset counts, never connection settings. Counts include all recorded Asset states. Use returned source IDs in data_asset_search, then actual Asset IDs in data_asset_get_lineage. Follow pagination; an Application owner is distinct from an Asset or Data Product owner."""
    return await runtime._execute(
        "source_system_search",
        request,
        lambda db, actor: service.search_source_systems(input, db, actor),
    )
