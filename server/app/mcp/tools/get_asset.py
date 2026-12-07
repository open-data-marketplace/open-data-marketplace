"""Marketplace MCP adapter for data_asset_get."""

from starlette.requests import Request

from app.mcp import (
    runtime,
    service,
)
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.schemas import (
    AssetSearchItem,
    GetAssetProjectionInput,
)
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def get_asset(
    input: GetAssetProjectionInput, request: Request = _HTTP_REQUEST
) -> AssetSearchItem:
    """Read a technical Asset by asset_id across all domains, including unlinked assets. Returns definition, type, source, product context, explicit/inherited/conflicting ownership and supported lineage levels. Product context is always bounded; product_relationships controls paging: at most 50 Products, explicit omission of Product definitions, authorized total/completeness and next_offset; continue with the same asset_id and product_relationships.offset. data_product remains the first readable membership regardless of offset or inclusion. Omitted paging controls use the default bounded page. Excludes raw connector payloads and credentials. Lineage remains a separate tool with its own permissions. Returned id -> data_quality_list_checks.data_asset_id for bounded check/outcome navigation; follow check IDs to data_quality_get_check_history."""
    # A known Asset ID is resolved directly without ambiguous name searching.
    return await runtime._execute(
        "data_asset_get",
        request,
        lambda db, _actor: service.get_asset(
            input.asset_id, db, product_relationships=input.product_relationships
        ),
    )
