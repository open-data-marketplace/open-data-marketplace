"""Marketplace MCP adapter for source_system_list_disabled_asset_owners."""

from starlette.requests import Request

from app.mcp import (
    governance_continuity,
    runtime,
)
from app.mcp.governance_continuity import (
    DataSourcesWithDisabledOwnersInput,
    DataSourcesWithDisabledOwnersResponse,
)
from app.mcp.runtime import _HTTP_REQUEST, _MATURITY_TOOL_SCOPE, mcp
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def get_data_sources_with_inactive_asset_owners(
    input: DataSourcesWithDisabledOwnersInput, request: Request = _HTTP_REQUEST
) -> DataSourcesWithDisabledOwnersResponse:
    """Rank Source systems by active linked Assets whose direct or nearest inherited Data Owner is disabled. This checks Asset ownership, not the Source system Application owner. Includes bounded Asset/owner evidence, distinct owner and Asset counts, separately counted unowned Assets, threshold and pagination. User status is only enabled/disabled in the current model; inactive counts are unsupported, never inferred from login history."""
    return await runtime._execute(
        "source_system_list_disabled_asset_owners",
        request,
        lambda db, actor: (
            governance_continuity.get_data_sources_with_disabled_asset_owners(
                db, actor, input
            )
        ),
        scope=_MATURITY_TOOL_SCOPE,
    )
