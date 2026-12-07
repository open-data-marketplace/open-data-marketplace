"""Marketplace MCP adapter for data_product_list_quality_gaps."""

from starlette.requests import Request

from app.mcp import data_quality_insights as quality_insights
from app.mcp import runtime
from app.mcp.data_quality_insights import (
    DataQualityInsightPage,
    ProductsWithoutCoverageInput,
)
from app.mcp.runtime import _HTTP_REQUEST, _MATURITY_TOOL_SCOPE, mcp
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def get_data_products_without_quality_coverage(
    input: ProductsWithoutCoverageInput, request: Request = _HTTP_REQUEST
) -> DataQualityInsightPage:
    """Optional data_product_id intersects existing filters before evaluation; in Use Case risk it restricts the contributing Product, not merely the consumer list. Find Products with Assets but zero active checks. Products with no Assets and Products with checks but no valid results are counted separately, not misreported as this exact no-check gap. Supports Data Domain, owner and bounded pagination."""
    return await runtime._execute(
        "data_product_list_quality_gaps",
        request,
        lambda db, actor: quality_insights.get_data_products_without_quality_coverage(
            db, actor, input
        ),
        scope=_MATURITY_TOOL_SCOPE,
    )
