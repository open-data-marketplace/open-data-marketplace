"""Marketplace MCP adapter for data_management_list_governance_gaps."""

from starlette.requests import Request

from app.mcp import governance_gaps, runtime
from app.mcp.governance_gaps import FindGovernanceGapsInput, FindGovernanceGapsResponse
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def find_governance_gaps(
    input: FindGovernanceGapsInput, request: Request = _HTTP_REQUEST
) -> FindGovernanceGapsResponse:
    """Find missing descriptions/definitions and missing ownership across ALL domains, including readable private glossaries and unlinked Assets; human callers retain glossary privacy. Check Products, Use Cases, Domains, Assets, Glossaries, Business Terms and Source systems. Missing ownership applies to Assets without any explicit/inherited Data Owner and Source systems without an Application owner. Other entity owners are required by the database. Conflicting inherited owners are not classified as missing. Filters are entity_types, gap_types, optional literal name query, limit and offset; requested checks run before counting and pagination. Returns distinct records, missing fields, explicit rule explanations and safe links. Does not score quality, infer governance policy or change records."""
    # The explicit global read grant uses the same authentication, audit and safe error handling as discovery.
    return await runtime._execute(
        "data_management_list_governance_gaps",
        request,
        lambda db, actor: governance_gaps.find_governance_gaps(input, db, actor),
    )
