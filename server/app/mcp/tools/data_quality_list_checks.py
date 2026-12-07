"""Marketplace MCP adapter for data_quality_list_checks."""

from starlette.requests import Request

from app.mcp import navigation, runtime
from app.mcp.navigation import QualityChecksInput, QualityChecksPage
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
async def data_quality_list_checks(
    input: QualityChecksInput, request: Request = _HTTP_REQUEST
) -> QualityChecksPage:
    """PURPOSE: List configured checks and latest authoritative outcomes for one Asset, including recorded values, thresholds and freshness.
    WHEN TO USE: Investigate Asset quality after Product or explicit Term navigation.
    INPUTS: data_asset_id from data_product_get.linked_data_assets[].id or business_term_get.mapped_assets[].asset_id; optional latest_outcome filters before pagination.
    OUTPUTS: items contain check IDs, definitions, Asset identity and latest Result/Execution IDs; evidence, authorized total and next_offset describe this page.
    WORKS WITH: items[].id -> data_quality_get_check_history.data_quality_check_id. Repeat with offset=next_offset until has_more=false or sufficient evidence is gathered.
    LIMITATIONS: stale evidence may yield not_evaluated, not current failure. Never infer outcomes from check names. Oversize fields are explicitly omitted. Current catalogue authorization and individual external-agent grant/Asset scope apply; references grant no access."""
    # Invoke checked reads through the existing authenticated execution boundary.
    return await runtime._execute(
        "data_quality_list_checks",
        request,
        lambda db, actor: navigation.list_checks(db, actor, input),
    )
