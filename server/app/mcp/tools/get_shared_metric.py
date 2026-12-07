"""Marketplace MCP adapter for data_management_get_metric."""

from starlette.requests import Request

from app.data_management_maturity.metric_catalogue import BY_ID
from app.data_management_maturity.metric_measurement import list_metric_population
from app.data_management_maturity.metric_measurement import (
    measure as measure_shared_metric,
)
from app.mcp import (
    runtime,
    service,
)
from app.mcp.runtime import _HTTP_REQUEST, _MATURITY_TOOL_SCOPE, mcp
from app.mcp.schemas import GetSharedMetricInput, SharedMetricDetail
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def get_shared_metric(
    input: GetSharedMetricInput, request: Request = _HTTP_REQUEST
) -> SharedMetricDetail:
    """Measure registered Product reuse, explicit CDE configured coverage or recorded Value gaps using the versioned catalogue and enterprise maturity authorization. Returns authoritative metric_id, definition/version, eligible population, relationship basis, numerator/denominator, scope and completeness. Optionally set records_population=numerator or denominator with records_offset/limit for exact stable name/ID pages. records_page.next_offset feeds this tool's records_offset with the same filters. CDE records return business_term_id for business_term_get(..., include_mapped_assets=true); approved unmapped CDEs remain in the denominator. Explicit mapping coverage is distinct from legacy cde_list_product_quality_gaps Product-derived findings, and proves neither execution nor passing quality. Record-page totals/completeness cover readable identities only; authorization_filtered and metric_population_complete distinguish that list from the enterprise aggregate. Unknown arguments are rejected, never ignored."""

    def read(db, actor):
        # The optional drill-down uses the exact same checked population and snapshot as the headline.
        service.authorize_maturity_enterprise(actor)
        result = measure_shared_metric(
            db,
            actor,
            input.metric_id,
            domain_ids=input.domain_ids,
            include_enterprise_shared=input.include_enterprise_shared,
            include_unassigned=input.include_unassigned,
        )
        page = (
            list_metric_population(
                db,
                actor,
                result,
                population=input.records_population,
                offset=input.records_offset,
                limit=input.records_limit,
            )
            if input.records_population is not None
            else None
        )
        return SharedMetricDetail(
            **result.model_dump(), definition=BY_ID[result.metric_id], records_page=page
        )

    return await runtime._execute(
        "data_management_get_metric",
        request,
        read,
        scope=_MATURITY_TOOL_SCOPE,
    )
