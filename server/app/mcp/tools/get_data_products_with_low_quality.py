"""Marketplace MCP adapter for data_product_list_low_quality."""

from starlette.requests import Request

from app.mcp import data_quality_insights as quality_insights
from app.mcp import runtime
from app.mcp.data_quality_insights import (
    DataQualityInsightPage,
    ProductsWithLowQualityInput,
)
from app.mcp.runtime import _HTTP_REQUEST, _MATURITY_TOOL_SCOPE, mcp
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def get_data_products_with_low_quality(
    input: ProductsWithLowQualityInput, request: Request = _HTTP_REQUEST
) -> DataQualityInsightPage:
    """Optional data_product_id intersects existing filters before evaluation; in Use Case risk it restricts the contributing Product, not merely the consumer list. Find Products with known scores strictly below maximum_score (default 80), plus critical Red overrides even above the threshold or with a null score. High-scoring Amber is not included by default. Explicit rag_status replaces numeric/critical selection; unknown assessments are always excluded, even with rag_status=unknown. Inclusive minimum_coverage filters mean evidence coverage for every selection, including critical Red. Returns current score/RAG, Asset/check references, selection-policy identifier in limitations, and stable severity/score/name/ID pagination. Use returned entity_id with data_product_get(data_product_id); no historical trend or proven business impact. Requires maturity-read authorization."""
    return await runtime._execute(
        "data_product_list_low_quality",
        request,
        lambda db, actor: quality_insights.get_data_products_with_low_quality(
            db, actor, input
        ),
        scope=_MATURITY_TOOL_SCOPE,
    )
