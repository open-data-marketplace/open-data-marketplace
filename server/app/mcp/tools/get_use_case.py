"""Marketplace MCP adapter for use_case_get."""

from starlette.requests import Request

from app.mcp import (
    runtime,
    service,
)
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.schemas import (
    GetUseCaseInput,
    UseCaseDetail,
)
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def get_use_case(
    input: GetUseCaseInput, request: Request = _HTTP_REQUEST
) -> UseCaseDetail:
    """Read a Use Case by use_case_id across all domains. Returns saved strategic importance, controlled drivers, justification and assessment identity/time independently of Business Value. Returns definition, objective, lifecycle, owner, domain and saved business_values with type, category, exact decimal estimate, unit, frequency/period, impact, description and source. Qualitative values have null estimates/units; estimates are not verified results. business_values_truncated indicates further saved benefits. Does not generate or save benefits, or create, approve or submit Data Use Contracts."""
    # Reading business context never expands contract or stewardship permissions.
    return await runtime._execute(
        "use_case_get",
        request,
        lambda db, _actor: service.get_use_case(input.use_case_id, db),
    )
