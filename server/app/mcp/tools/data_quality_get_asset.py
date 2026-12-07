"""Expose authoritative, bounded Asset quality evidence through authenticated MCP."""

from starlette.requests import Request

from app.mcp import runtime
from app.mcp.asset_quality import (
    AssetQualityEvidence,
    AssetQualityInput,
    read_asset_quality,
)
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.transport import documented_tool


@documented_tool(
    mcp,
    annotations={
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def data_quality_get_asset(
    input: AssetQualityInput, request: Request = _HTTP_REQUEST
) -> AssetQualityEvidence:
    """PURPOSE: Retrieve authoritative current Asset quality, monitoring, bounded checks/history, explicit Term/CDE context and directly linked authorized Issues without executing checks or persisting assessments.
    WHEN TO USE: Explain one Asset's quality position, missing monitoring, critical Red overrides or descendant aggregation; not speculative root-cause analysis.
    INPUTS: asset_id from data_asset_search.items[].id, data_asset_get.id or Product linked Asset IDs; history_days 1–90 (default 30); include_history/checks/coverage/issues default true; offset and limit page independent sections.
    OUTPUTS: effective and direct backend scores, exact RAG, policy version, failure-first checks, recorded Results/Executions, direct stored daily trend, coverage diagnostics and stable IDs; each section reports authorized total, completeness and next_offset.
    WORKS WITH: checks.items[].check.id -> data_quality_get_check_history.data_quality_check_id; issues.items[].data_issue_id -> data_issue_get.data_issue_id; business_terms.items[].id -> business_term_get.business_term_id.
    WORKFLOW GUIDANCE: repeat this tool with each section's next_offset and unchanged selectors; inspect relevant check history or Issue details only when needed. Zero is measured quality; null means unavailable. Configured coverage does not prove execution or passing quality.
    LIMITATIONS: parent checks do not cover children; descendant aggregation is not inheritance. Historical observations use recorded outcomes and current authorized containment; stored direct daily points may carry forward and do not classify trend direction. Individual Agent grant and Asset scope apply; independent Agents receive restricted Issues and no whole-CDE coverage classification. References grant no access. Oversize fields are marked; scopes exceeding safe bounds fail explicitly."""
    # Standalone MCP observations use resource identities without requiring a browser conversation.
    return await runtime._execute(
        "data_quality_get_asset",
        request,
        lambda db, actor: read_asset_quality(db, actor, input),
    )
