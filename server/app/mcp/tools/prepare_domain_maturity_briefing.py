"""Marketplace MCP adapter for data_domain_analyze_maturity."""

from starlette.requests import Request

from app.data_management_maturity import advanced as maturity_advanced
from app.data_management_maturity.advanced_schemas import (
    BriefingRequest,
    BriefingResponse,
)
from app.mcp import (
    runtime,
    service,
)
from app.mcp.runtime import _HTTP_REQUEST, _MATURITY_TOOL_SCOPE, mcp
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def prepare_domain_maturity_briefing(
    input: BriefingRequest,
    request: Request = _HTTP_REQUEST,
) -> BriefingResponse:
    """Prepare deterministic structured review evidence for one explicit Data Domain, optionally descendants, in one snapshot/effective date. Includes exact metrics and bounded findings, overlapping gaps, Sources, contractual diagnostics and responsibilities. Discussion questions are suggestions, not agreed actions. No model call, persistence, history or score."""
    return await runtime._execute(
        "data_domain_analyze_maturity",
        request,
        lambda db, actor: (
            service.authorize_maturity_enterprise(actor),
            maturity_advanced.prepare_domain_maturity_briefing(db, actor, input),
        )[1],
        scope=_MATURITY_TOOL_SCOPE,
    )
