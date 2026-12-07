"""Marketplace MCP adapter for data_management_list_maturity_indicators."""

from starlette.requests import Request

from app.data_management_maturity import service as maturity_service
from app.mcp import (
    runtime,
    service,
)
from app.mcp.maturity_schemas import (
    ListMaturityIndicatorsInput,
    MaturityIndicatorsResponse,
)
from app.mcp.runtime import _HTTP_REQUEST, _MATURITY_TOOL_SCOPE, mcp
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def list_maturity_indicators(
    input: ListMaturityIndicatorsInput, request: Request = _HTTP_REQUEST
) -> MaturityIndicatorsResponse:
    """List deterministic KPI definitions for current-state Data Management Maturity. Scope is enterprise, read-only, and does not infer historical trends or an overall score. Definitions include direction, eligible population rules, and caveats; contractual coverage means current approved contracts, not runtime usage."""
    return await runtime._execute(
        "data_management_list_maturity_indicators",
        request,
        lambda _db, actor: (
            service.authorize_maturity_enterprise(actor),
            MaturityIndicatorsResponse.current(
                list(maturity_service.list_definitions(actor))
            ),
        )[1],
        scope=_MATURITY_TOOL_SCOPE,
    )
