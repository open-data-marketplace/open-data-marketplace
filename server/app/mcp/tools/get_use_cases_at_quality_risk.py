"""Marketplace MCP adapter for use_case_list_quality_risks."""

from starlette.requests import Request

from app.mcp import data_quality_insights as quality_insights
from app.mcp import runtime
from app.mcp.data_quality_insights import (
    DataQualityInsightPage,
    UseCasesAtQualityRiskInput,
)
from app.mcp.runtime import _HTTP_REQUEST, _MATURITY_TOOL_SCOPE, mcp
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def get_use_cases_at_quality_risk(
    input: UseCasesAtQualityRiskInput, request: Request = _HTTP_REQUEST
) -> DataQualityInsightPage:
    """Optional data_product_id intersects existing filters before evaluation; in Use Case risk it restricts the contributing Product, not merely the consumer list. Trace potential risk only through explicit Use Case–Data Product associations and current Product RAG. Defaults to Red and Amber; reports relevant fresh warning/failure checks and states that actual business impact is unverified. Unknown quality is not treated as poor."""
    return await runtime._execute(
        "use_case_list_quality_risks",
        request,
        lambda db, actor: quality_insights.get_use_cases_at_quality_risk(
            db, actor, input
        ),
        scope=_MATURITY_TOOL_SCOPE,
    )
