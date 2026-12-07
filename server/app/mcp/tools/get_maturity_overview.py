"""Marketplace MCP adapter for data_management_get_maturity."""

from starlette.requests import Request

from app.data_management_maturity import service as maturity_service
from app.mcp import (
    runtime,
    service,
)
from app.mcp.maturity_schemas import (
    MaturityOverviewInput,
    MaturityOverviewResponse,
)
from app.mcp.runtime import (
    _HTTP_REQUEST,
    _MATURITY_TOOL_SCOPE,
    _maturity_limitations,
    mcp,
)
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def get_maturity_overview(
    input: MaturityOverviewInput, request: Request = _HTTP_REQUEST
) -> MaturityOverviewResponse:
    """Evaluate selected maturity indicators over the requested enterprise scope and Data Domain filters. Returns summary metrics, direct domain rows, shared/unassigned buckets, applied filters, definition versions, and evaluation metadata. Measurements are current-state only and counts-based."""
    return await runtime._execute(
        "data_management_get_maturity",
        request,
        lambda db, actor: (
            service.authorize_maturity_enterprise(actor),
            MaturityOverviewResponse(
                overview=maturity_service.get_overview(
                    db,
                    actor,
                    domain_ids=input.domain_ids,
                    domain_scope=input.domain_scope,
                    kpi_keys=list(input.kpi_keys)
                    if input.kpi_keys is not None
                    else None,
                    include_enterprise_shared=input.include_enterprise_shared,
                    include_unassigned=input.include_unassigned,
                ),
                limitations=_maturity_limitations(),
            ),
        )[1],
        scope=_MATURITY_TOOL_SCOPE,
    )
