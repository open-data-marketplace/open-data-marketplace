"""Read-only, server-filtered browsing of human and agent MCP invocation history."""

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.authorization.policy import require_admin
from app.external_agents.model import AgentInvocation
from app.mcp.log_schemas import McpCallerKind, McpLogEntry, McpLogPage, McpOutcome
from app.users.model import User


def list_mcp_invocations(
    db: Session,
    actor: User,
    *,
    offset: int = 0,
    limit: int = 100,
    outcome: McpOutcome | None = None,
    caller_kind: McpCallerKind | None = None,
    actor_search: str = "",
    tool_search: str = "",
) -> McpLogPage:
    # Aggregate caller history requires an administrator browser session, independent of MCP grants.
    require_admin(actor)
    query = select(
        AgentInvocation.id,
        AgentInvocation.created_at.label("timestamp"),
        AgentInvocation.caller_kind,
        AgentInvocation.agent_id,
        AgentInvocation.agent_name,
        AgentInvocation.username,
        AgentInvocation.email,
        AgentInvocation.domain_id,
        AgentInvocation.tool_name,
        AgentInvocation.action,
        AgentInvocation.correlation_id,
        AgentInvocation.outcome,
        AgentInvocation.status_code,
        AgentInvocation.duration_ms,
    )
    # Filters apply to stored snapshots, so deleted or renamed callers remain searchable.
    if outcome:
        query = query.where(AgentInvocation.outcome == outcome)
    if caller_kind:
        query = query.where(AgentInvocation.caller_kind == caller_kind)
    search = actor_search.strip()
    if search:
        matches = [
            AgentInvocation.username.icontains(search, autoescape=True),
            AgentInvocation.email.icontains(search, autoescape=True),
            AgentInvocation.agent_name.icontains(search, autoescape=True),
        ]
        if search.isascii() and search.isdecimal() and len(search) <= 10:
            identifier = int(search)
            if identifier <= 2_147_483_647:
                matches.append(AgentInvocation.agent_id == identifier)
        query = query.where(or_(*matches))
    if tool_search.strip():
        query = query.where(
            AgentInvocation.tool_name.icontains(tool_search.strip(), autoescape=True)
        )
    total = (
        db.scalar(query.with_only_columns(func.count(), maintain_column_froms=True))
        or 0
    )
    # Timestamp ties use receipt IDs to keep page boundaries deterministic.
    records = db.execute(
        query.order_by(AgentInvocation.created_at.desc(), AgentInvocation.id.desc())
        .offset(offset)
        .limit(limit)
    ).mappings()
    return McpLogPage(
        items=[McpLogEntry.model_validate(row) for row in records],
        total=total,
        offset=offset,
        limit=limit,
    )
