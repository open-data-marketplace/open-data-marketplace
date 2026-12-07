"""Marketplace MCP adapter for cde_search."""

from starlette.requests import Request

from app.mcp import (
    runtime,
    service,
)
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.schemas import (
    SearchCriticalDataElementsInput,
    SearchCriticalDataElementsResponse,
)
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def search_critical_data_elements(
    input: SearchCriticalDataElementsInput, request: Request = _HTTP_REQUEST
) -> SearchCriticalDataElementsResponse:
    """Search CDEs by Term wording, justification or business impact with domain_ids, owner_ids, PROPOSED/APPROVED/RETIRED status and limit/offset. Returns CDE id, authoritative business_term_id and business_term_name, scope and governance metadata. Pass business_term_id to business_term_get(business_term_id, include_mapped_assets=true) for explicit Asset mappings. Search includes different lifecycle populations from the approved-CDE coverage metric: use data_management_get_metric for that measurement. Humans retain Term privacy; independently granted external agents see only their own designation domain with readable public Terms, excluding Enterprise/cross-domain designations. Read only; references never grant access."""
    # Standard execution enforces credentials, explicit grants, domain scope, audit receipts and safe errors.
    return await runtime._execute(
        "cde_search",
        request,
        lambda db, actor: service.search_critical_data_elements(input, db, actor),
    )
