"""Marketplace MCP adapter for data_asset_get_lineage."""

from starlette.requests import Request

from app.assets.lineage_schemas import LineageGraphResponse
from app.mcp import (
    runtime,
    service,
)
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.schemas import (
    GetLineageInput,
)
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def get_lineage(
    input: GetLineageInput, request: Request = _HTTP_REQUEST
) -> LineageGraphResponse:
    """Read recorded upstream/downstream table or column data_flow dependencies. Edges point upstream to downstream; empty or truncated graphs do not prove completeness. External agents can read Assets linked to a Data Product in their assigned Data Domain and eligible children reached through containment. A successful lineage write does not by itself grant graph access. Use an Asset ID returned by data_asset_search."""
    return await runtime._execute(
        "data_asset_get_lineage",
        request,
        lambda db, actor: service.get_lineage(input, db, actor),
    )
