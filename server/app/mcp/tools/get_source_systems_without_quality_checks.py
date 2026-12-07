"""Marketplace MCP adapter for source_system_list_quality_gaps."""

from starlette.requests import Request

from app.mcp import data_quality_insights as quality_insights
from app.mcp import runtime
from app.mcp.data_quality_insights import (
    DataQualityInsightPage,
    SourceSystemsWithoutChecksInput,
)
from app.mcp.runtime import _HTTP_REQUEST, _MATURITY_TOOL_SCOPE, mcp
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def get_source_systems_without_quality_checks(
    input: SourceSystemsWithoutChecksInput, request: Request = _HTTP_REQUEST
) -> DataQualityInsightPage:
    """Find Source Systems with active Assets lacking active checks, including zero-check and partial-coverage findings. Null Data Domain means enterprise-shared; optional Application Domain includes its descendants. No Assets are reported separately; pagination is bounded."""
    return await runtime._execute(
        "source_system_list_quality_gaps",
        request,
        lambda db, actor: quality_insights.get_source_systems_without_quality_checks(
            db, actor, input
        ),
        scope=_MATURITY_TOOL_SCOPE,
    )
