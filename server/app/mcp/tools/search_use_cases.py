"""Marketplace MCP adapter for use_case_search."""

from starlette.requests import Request

from app.mcp import (
    runtime,
    service,
)
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.schemas import (
    SearchUseCasesInput,
    SearchUseCasesResponse,
)
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def search_use_cases(
    input: SearchUseCasesInput, request: Request = _HTTP_REQUEST
) -> SearchUseCasesResponse:
    """Find authorized use cases by business scenario or saved benefit name/description. Also searches strategic justification and registered driver labels. Optional strategic_importances and strategic_drivers use OR within each dimension and AND across dimensions. Returns saved strategic assessment and attribution alongside objectives, owner, linked products and structured business_values, with exact decimal estimates, recurrence, impact and provenance. Estimates are not verified results; business_values_truncated indicates further saved benefits. Does not generate or save benefits."""
    return await runtime._execute(
        "use_case_search",
        request,
        lambda db, actor: service.search_use_cases(input, db, actor),
    )
