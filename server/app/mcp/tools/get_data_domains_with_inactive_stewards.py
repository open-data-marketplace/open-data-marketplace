"""Marketplace MCP adapter for data_domain_list_disabled_stewards."""

from starlette.requests import Request

from app.mcp import (
    governance_continuity,
    runtime,
)
from app.mcp.governance_continuity import (
    DataDomainsWithDisabledStewardsInput,
    DataDomainsWithDisabledStewardsResponse,
)
from app.mcp.runtime import _HTTP_REQUEST, _MATURITY_TOOL_SCOPE, mcp
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def get_data_domains_with_inactive_stewards(
    input: DataDomainsWithDisabledStewardsInput, request: Request = _HTTP_REQUEST
) -> DataDomainsWithDisabledStewardsResponse:
    """Rank Data Domains by disabled direct Data Steward or Lead Data Steward assignments, not domain owners or inherited responsibilities. Returns per-role totals, distinct affected people, bounded assignment evidence and remaining enabled role coverage. User status is only enabled/disabled in the current model; inactive counts are unsupported, never inferred from login history."""
    return await runtime._execute(
        "data_domain_list_disabled_stewards",
        request,
        lambda db, actor: governance_continuity.get_data_domains_with_disabled_stewards(
            db, actor, input
        ),
        scope=_MATURITY_TOOL_SCOPE,
    )
