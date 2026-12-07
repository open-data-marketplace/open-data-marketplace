"""Marketplace MCP adapter for data_management_list_overlapping_gaps."""

from starlette.requests import Request

from app.data_management_maturity import advanced as maturity_advanced
from app.data_management_maturity.advanced_schemas import (
    OverlapRequest,
    OverlapResponse,
)
from app.mcp import (
    runtime,
    service,
)
from app.mcp.runtime import _HTTP_REQUEST, _MATURITY_TOOL_SCOPE, mcp
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def find_overlapping_maturity_gaps(
    input: OverlapRequest,
    request: Request = _HTTP_REQUEST,
) -> OverlapResponse:
    """Find all_of/any_of overlapping compatible Product or Asset gap indicators in SQL. Exact eligible/matching totals are independent of paginated records. This is not a new KPI or maturity score."""
    return await runtime._execute(
        "data_management_list_overlapping_gaps",
        request,
        lambda db, actor: (
            service.authorize_maturity_enterprise(actor),
            maturity_advanced.find_overlapping_maturity_gaps(db, actor, input),
        )[1],
        scope=_MATURITY_TOOL_SCOPE,
    )
