"""Marketplace MCP adapter for data_product_search."""

from starlette.requests import Request

from app.mcp import (
    runtime,
    service,
)
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.schemas import (
    SearchDataProductsInput,
    SearchDataProductsResponse,
)
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def search_data_products(
    input: SearchDataProductsInput, request: Request = _HTTP_REQUEST
) -> SearchDataProductsResponse:
    """Find authorized Marketplace data products matching a business need."""
    return await runtime._execute(
        "data_product_search",
        request,
        lambda db, actor: service.search_data_products(input, db, actor),
    )
