"""Marketplace MCP adapter for business_term_get."""

from starlette.requests import Request

from app.mcp import (
    runtime,
    service,
)
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.schemas import (
    BusinessTermDetail,
    GetBusinessTermInput,
)
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def get_business_term(
    input: GetBusinessTermInput, request: Request = _HTTP_REQUEST
) -> BusinessTermDetail:
    """Read a Term by business_term_id, including IDs from cde_search. Returns canonical definition, owner, glossary/domain and lifecycle. Set include_mapped_assets=true for a bounded explicit Term-to-Asset page, with mapped_assets_offset/limit; returned asset_id feeds data_asset_get(asset_id). Each has_active_check is a direct configured-check fact on a non-archived mapped Asset, not execution, freshness or passing quality. Mapping expansion independently checks Term privacy and requires external agents' data_asset_get grant. Product-derived links and parent checks do not establish this mapping. Use data_management_get_metric with the CDE configured-coverage metric for the authoritative headline and exact population records. Returned mapped_assets[].asset_id -> data_quality_list_checks.data_asset_id for authorized check details and outcomes."""
    # All direct metadata reads use the same authenticated, granted and audited MCP boundary.
    return await runtime._execute(
        "business_term_get",
        request,
        lambda db, actor: service.get_business_term(
            input.business_term_id,
            db,
            actor,
            include_mapped_assets=input.include_mapped_assets,
            mapped_assets_offset=input.mapped_assets_offset,
            mapped_assets_limit=input.mapped_assets_limit,
        ),
    )
