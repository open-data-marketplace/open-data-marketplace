"""Marketplace MCP adapter for use_case_list_value_gaps."""

from starlette.requests import Request

from app.mcp import (
    runtime,
    value_insights,
)
from app.mcp.runtime import _HTTP_REQUEST, _MATURITY_TOOL_SCOPE, mcp
from app.mcp.transport import documented_tool
from app.mcp.value_insights import (
    FindUseCasesWithoutBusinessValueInput,
    FindUseCasesWithoutBusinessValueResponse,
)


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def find_use_cases_without_meaningful_business_value(
    input: FindUseCasesWithoutBusinessValueInput, request: Request = _HTTP_REQUEST
) -> FindUseCasesWithoutBusinessValueResponse:
    """Find active Use Cases whose registered Business Values are missing, incomplete or fewer than the minimum. Uses the maturity completeness policy: valid measurement and recurrence plus an informative name or description. finding_type is no_business_value_evidence, incomplete_business_value_evidence or below_minimum_meaningful_business_values; each item lists bounded Business Value evidence with failed checks. Threshold default 1 (override with minimum_meaningful_business_values), optional data_domain_id and pagination. Checks metadata completeness, not verified financial outcomes."""
    return await runtime._execute(
        "use_case_list_value_gaps",
        request,
        lambda db, actor: (
            value_insights.find_use_cases_without_meaningful_business_value(
                db, actor, input
            )
        ),
        scope=_MATURITY_TOOL_SCOPE,
    )
