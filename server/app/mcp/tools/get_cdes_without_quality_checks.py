"""Marketplace MCP adapter for cde_list_product_quality_gaps."""

from starlette.requests import Request

from app.mcp import data_quality_insights as quality_insights
from app.mcp import runtime
from app.mcp.data_quality_insights import (
    CDEWithoutChecksInput,
    DataQualityInsightPage,
)
from app.mcp.runtime import _HTTP_REQUEST, _MATURITY_TOOL_SCOPE, mcp
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def get_cdes_without_quality_checks(
    input: CDEWithoutChecksInput, request: Request = _HTTP_REQUEST
) -> DataQualityInsightPage:
    """Find non-retired CDEs with no active checks on Assets reached through published Business Term–Data Product links. This is legacy Product-derived coverage, not cde.configured_quality_coverage_pct, which uses approved CDEs and explicit Term–Asset mappings via data_management_get_metric. Distinguishes unresolved mapping from no checks; optional Data Domain/criticality filters; default page 25, max 50."""
    return await runtime._execute(
        "cde_list_product_quality_gaps",
        request,
        lambda db, actor: quality_insights.get_cdes_without_quality_checks(
            db, actor, input
        ),
        scope=_MATURITY_TOOL_SCOPE,
    )
