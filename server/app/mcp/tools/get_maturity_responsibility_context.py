"""Marketplace MCP adapter for data_management_get_responsibilities."""

from starlette.requests import Request

from app.data_management_maturity import advanced as maturity_advanced
from app.data_management_maturity.advanced_schemas import (
    ResponsibilitiesRequest,
    ResponsibilitiesResponse,
)
from app.mcp import (
    runtime,
    service,
)
from app.mcp.runtime import _HTTP_REQUEST, _MATURITY_TOOL_SCOPE, mcp
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def get_maturity_responsibility_context(
    input: ResponsibilitiesRequest,
    request: Request = _HTTP_REQUEST,
) -> ResponsibilitiesResponse:
    """Resolve existing accountable owners and supporting responsibilities for up to 20 identified findings. Data Custodians, Application Owners and Data Stewards are not automatically Data Owners. Missing/conflicting owners remain explicit; disabled assignments retain KPI treatment. Returns minimal people summaries, never guesses an assignee or creates work."""
    return await runtime._execute(
        "data_management_get_responsibilities",
        request,
        lambda db, actor: (
            service.authorize_maturity_enterprise(actor),
            maturity_advanced.get_maturity_responsibility_context(db, actor, input),
        )[1],
        scope=_MATURITY_TOOL_SCOPE,
    )
