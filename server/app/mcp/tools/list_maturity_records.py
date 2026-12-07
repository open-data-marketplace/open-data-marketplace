"""Marketplace MCP adapter for data_management_list_maturity_records."""

from starlette.requests import Request

from app.data_management_maturity import service as maturity_service
from app.mcp import (
    runtime,
    service,
)
from app.mcp.maturity_schemas import (
    MaturityRecordsInput,
    MaturityRecordsResponse,
)
from app.mcp.runtime import (
    _HTTP_REQUEST,
    _MATURITY_TOOL_SCOPE,
    _maturity_records_response,
    mcp,
)
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def list_maturity_records(
    input: MaturityRecordsInput, request: Request = _HTTP_REQUEST
) -> MaturityRecordsResponse:
    """Return a bounded numerator or denominator page for one maturity KPI. Supports enterprise scope filters, bucket/domain targeting, stable reason codes, canonical entity links, sorting, and pagination metadata. Distinct cross-domain contractual consumers remain part of qualification when relevant."""
    return await runtime._execute(
        "data_management_list_maturity_records",
        request,
        lambda db, actor: (
            service.authorize_maturity_enterprise(actor),
            _maturity_records_response(
                maturity_service.get_records(
                    db,
                    actor,
                    input.kpi_key,
                    population=input.population,
                    domain_ids=input.domain_ids,
                    domain_scope=input.domain_scope,
                    include_enterprise_shared=input.include_enterprise_shared,
                    include_unassigned=input.include_unassigned,
                    domain_id=input.domain_id,
                    bucket=input.bucket,
                    page=input.page,
                    page_size=input.page_size,
                    sort_by=input.sort_by,
                    sort_order=input.sort_order,
                    source_system_ids=input.source_system_ids,
                    source_unassigned=input.source_unassigned,
                ),
                sort_by=input.sort_by,
                sort_order=input.sort_order,
            ),
        )[1],
        scope=_MATURITY_TOOL_SCOPE,
    )
