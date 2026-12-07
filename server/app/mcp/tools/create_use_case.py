"""Marketplace MCP adapter for use_case_create."""

from starlette.requests import Request

from app.mcp import (
    runtime,
    service,
)
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.schemas import (
    CreateUseCaseInput,
    CreateUseCaseResponse,
)
from app.mcp.transport import documented_tool
from app.use_cases.schemas import UseCaseWrite


@documented_tool(
    mcp,
    annotations={
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
    },
)
async def create_use_case(
    input: CreateUseCaseInput, request: Request = _HTTP_REQUEST
) -> CreateUseCaseResponse:
    """Create a Use Case only when requested by the caller. Supply name, description, business_objective, offensive/defensive type, an existing domain_id and human use_case_owner_id; status defaults to proposed. Optional strategic_importance, strategic_drivers and strategic_justification are independent of Business Value. High/Critical require nonblank justification. Only an authorized human can assess strategy; assessor identity/time are server-owned. Optional business_term_ids must be existing, readable, non-archived Terms. Human callers need domain management authority and, unless administrators, must assign themselves as owner. Independent agents need the use_case_create grant and Steward or Lead Data Steward role in the exact assigned domain; they may select an existing human owner. Returns saved fields, ID, timestamps and Marketplace URL. This creates metadata only, not a contract or data access. Supply a fresh request_id UUID for each creation intent and reuse it with identical input after cancellation or an uncertain response. It is scoped to the stable caller across credentials; changed input conflicts, and current authority is rechecked. Without request_id this remains non-idempotent: check use_case_search before repeating. Successful mutations and their content-free receipts commit atomically."""
    return await runtime._execute(
        "use_case_create",
        request,
        lambda db, actor: service.create_use_case(
            UseCaseWrite.model_validate(input.model_dump(exclude={"request_id"})),
            db,
            actor,
            request_id=input.request_id,
        ),
    )
