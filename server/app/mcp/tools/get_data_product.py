"""Marketplace MCP adapter for data_product_get."""

from starlette.requests import Request

from app.mcp import (
    runtime,
    service,
)
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.schemas import (
    DataProductDetail,
    GetDataProductInput,
)
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def get_data_product(
    input: GetDataProductInput, request: Request = _HTTP_REQUEST
) -> DataProductDetail:
    """Retrieve an authorized Product with bounded linked_use_cases, linked_business_terms and linked_data_assets. Each *_meta distinguishes not requested, authorized empty, complete and paged lists; hidden counts/existence are not disclosed. Pass each next_offset back to this tool's use_cases_offset, business_terms_offset or data_assets_offset, keeping relationship_limit and include flags fixed. Returned IDs feed use_case_get(use_case_id), business_term_get(business_term_id) or data_asset_get(asset_id). Lists reflect current catalogue state, not a cross-call snapshot; a linked ID never grants access. Returned linked_data_assets[].id -> data_quality_list_checks.data_asset_id, then items[].id -> data_quality_get_check_history.data_quality_check_id for measured failures and history."""
    return await runtime._execute(
        "data_product_get",
        request,
        lambda db, actor: service.get_data_product(
            input.data_product_id,
            input.relationship_limit,
            input.include_relationships,
            input.include_owners,
            input.include_business_terms,
            input.include_data_assets,
            db,
            actor,
            use_cases_offset=input.use_cases_offset,
            business_terms_offset=input.business_terms_offset,
            data_assets_offset=input.data_assets_offset,
        ),
    )
