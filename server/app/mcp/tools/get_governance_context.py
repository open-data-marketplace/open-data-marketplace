"""Marketplace MCP adapter for data_management_get_governance_context."""

from starlette.requests import Request

from app.data_management_maturity import analysis as maturity_analysis
from app.mcp import (
    runtime,
    service,
)
from app.mcp.maturity_schemas import (
    GetGovernanceContextInput,
    MaturityGovernanceContextResponse,
)
from app.mcp.runtime import (
    _HTTP_REQUEST,
    _MATURITY_TOOL_SCOPE,
    _maturity_limitations,
    mcp,
)
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def get_governance_context(
    input: GetGovernanceContextInput, request: Request = _HTTP_REQUEST
) -> MaturityGovernanceContextResponse:
    """Return bounded governance context sections for supported entity types. Sections are explicit and validated per entity type; responses include applied scope, evaluation metadata, evidence pagination/truncation, and deterministic contract-vs-discovery distinctions."""
    return await runtime._execute(
        "data_management_get_governance_context",
        request,
        lambda db, actor: (
            service.authorize_maturity_enterprise(actor),
            MaturityGovernanceContextResponse(
                context=maturity_analysis.get_governance_context(
                    db,
                    actor,
                    input.entity_type,
                    input.entity_id,
                    sections=input.sections,
                    offset=input.offset,
                    limit=input.limit,
                ),
                limitations=_maturity_limitations(),
            ),
        )[1],
        scope=_MATURITY_TOOL_SCOPE,
    )
