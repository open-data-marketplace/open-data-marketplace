"""Marketplace MCP adapter for business_term_search."""

from starlette.requests import Request

from app.mcp import (
    runtime,
    service,
)
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.schemas import (
    SearchBusinessTermsInput,
    SearchBusinessTermsResponse,
)
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def search_business_terms(
    input: SearchBusinessTermsInput, request: Request = _HTTP_REQUEST
) -> SearchBusinessTermsResponse:
    """Find authorized business terms and definitions from Marketplace glossaries."""
    return await runtime._execute(
        "business_term_search",
        request,
        lambda db, actor: service.search_business_terms(input, db, actor),
    )
