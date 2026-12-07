"""Marketplace MCP adapter for source_system_analyze_maturity."""

from starlette.requests import Request

from app.data_management_maturity import advanced as maturity_advanced
from app.data_management_maturity.advanced_schemas import (
    SourcesRequest,
    SourcesResponse,
)
from app.mcp import (
    runtime,
    service,
)
from app.mcp.runtime import _HTTP_REQUEST, _MATURITY_TOOL_SCOPE, mcp
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def summarize_maturity_by_source_system(
    input: SourcesRequest,
    request: Request = _HTTP_REQUEST,
) -> SourcesResponse:
    """Compare Asset documentation, effective-owner and overlapping gaps by authoritative Source System attribution. Exact aggregates cover all matching Sources, not just returned rows. Null Source ID is the explicit unassigned bucket; use source_system_ids/source_unassigned for accurate records drill-down."""
    return await runtime._execute(
        "source_system_analyze_maturity",
        request,
        lambda db, actor: (
            service.authorize_maturity_enterprise(actor),
            maturity_advanced.summarize_maturity_by_source_system(db, actor, input),
        )[1],
        scope=_MATURITY_TOOL_SCOPE,
    )
