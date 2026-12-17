"""Marketplace MCP adapter for data_quality_get_check_history."""

from starlette.requests import Request

from app.mcp import navigation, runtime
from app.mcp.navigation import QualityHistoryInput, QualityHistoryPage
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
async def data_quality_get_check_history(
    input: QualityHistoryInput, request: Request = _HTTP_REQUEST
) -> QualityHistoryPage:
    """PURPOSE: Return one check definition, current authoritative outcome and bounded historical Results with execution timestamps/status.
    WHEN TO USE: Explain an observed check outcome and its history.
    INPUTS: data_quality_check_id from data_quality_list_checks.items[].id, data_quality_create_check.check_id or quality-insight check references; offset/limit page newest executed_at/ID first.
    OUTPUTS: check, items (Result ID, outcome, actual values, thresholds, executed_at), scoped executions, observation evidence and next_offset.
    WORKS WITH: check.asset_id -> data_asset_get.asset_id; repeat with offset=next_offset when has_more. Execution contexts contain no sibling Results.
    LIMITATIONS: archived outcomes are historical; absent/stale evidence is not passing quality. Thresholds are provider facts, not inferred rules. Oversize fields are explicitly omitted. An External agent needs this read grant and either ordinary catalogue access or its own Check on a currently eligible Asset in its exact effective Data Domain. Reauthorize before replay. Source references are not durable receipts."""
    # Invoke checked reads through the existing authenticated execution boundary.
    return await runtime._execute(
        "data_quality_get_check_history",
        request,
        lambda db, actor: navigation.check_history(db, actor, input),
    )
