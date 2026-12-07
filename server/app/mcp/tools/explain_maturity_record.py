"""Marketplace MCP adapter for data_management_analyze_maturity_record."""

from starlette.requests import Request

from app.data_management_maturity import analysis as maturity_analysis
from app.mcp import (
    runtime,
    service,
)
from app.mcp.maturity_schemas import (
    ExplainMaturityRecordInput,
    MaturityExplanationResponse,
)
from app.mcp.runtime import (
    _HTTP_REQUEST,
    _MATURITY_TOOL_SCOPE,
    _maturity_limitations,
    mcp,
)
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def explain_maturity_record(
    input: ExplainMaturityRecordInput, request: Request = _HTTP_REQUEST
) -> MaturityExplanationResponse:
    """Explain deterministically why one record is eligible or excluded, and whether it matches a KPI numerator. Returns stable reason codes, bounded evidence, pagination/truncation metadata, canonical entity link, and caveats from backend predicates without generating narrative advice."""
    return await runtime._execute(
        "data_management_analyze_maturity_record",
        request,
        lambda db, actor: (
            service.authorize_maturity_enterprise(actor),
            MaturityExplanationResponse(
                explanation=maturity_analysis.explain_record(
                    db,
                    actor,
                    input.kpi_key,
                    input.entity_id,
                    offset=input.offset,
                    limit=input.limit,
                ),
                limitations=_maturity_limitations(),
            ),
        )[1],
        scope=_MATURITY_TOOL_SCOPE,
    )
