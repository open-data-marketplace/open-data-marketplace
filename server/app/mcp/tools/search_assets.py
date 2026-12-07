"""Marketplace MCP adapter for data_asset_search."""

from starlette.requests import Request

from app.mcp import (
    runtime,
    service,
)
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.schemas import (
    SearchAssetsInput,
    SearchAssetsResponse,
)
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def search_assets(
    input: SearchAssetsInput, request: Request = _HTTP_REQUEST
) -> SearchAssetsResponse:
    """Find technical Assets by asset name/qualified name, source system name/ID or Data Product name/ID. Supplied filters intersect; names match literal substrings and may identify multiple records. Product filters follow direct recorded links only. Returns IDs, definitions, effective/conflicting ownership, source/product context and supported lineage levels. Product context is always bounded; product_relationships controls paging: default 25, maximum 50 Product relationships per Asset, explicit omission of Product definitions, authorized total/completeness and next_offset. Continue each Asset's page with data_asset_get(input.asset_id=items[].id, input.product_relationships.offset=items[].data_products_meta.next_offset). data_product remains the first readable membership independently of paging. Omitted paging controls use the default bounded page. Use actual returned IDs with data_asset_get_lineage; available levels do not prove lineage exists. Follow Asset pagination for more matches."""
    return await runtime._execute(
        "data_asset_search",
        request,
        lambda db, actor: service.search_assets(input, db, actor),
    )
