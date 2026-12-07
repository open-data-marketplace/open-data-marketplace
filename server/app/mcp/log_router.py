"""Administrator browser-session access to shared MCP invocation receipts."""

from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.core.dependencies import CurrentUser, DatabaseSession
from app.mcp.log_query import list_mcp_invocations
from app.mcp.log_schemas import McpCallerKind, McpLogPage, McpOutcome

router = APIRouter(prefix="/admin/mcp-log", tags=["MCP log"])


@router.get("", response_model=McpLogPage)
def read_mcp_log(
    db: DatabaseSession,
    current_user: CurrentUser,
    response: Response,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    outcome: McpOutcome | None = None,
    caller_kind: McpCallerKind | None = None,
    actor_search: Annotated[str, Query(max_length=255)] = "",
    tool_search: Annotated[str, Query(max_length=100)] = "",
) -> McpLogPage:
    # Caller identities belong only in the authenticated administrator view, never intermediary caches.
    response.headers["Cache-Control"] = "no-store"
    return list_mcp_invocations(
        db,
        current_user,
        offset=offset,
        limit=limit,
        outcome=outcome,
        caller_kind=caller_kind,
        actor_search=actor_search,
        tool_search=tool_search,
    )
