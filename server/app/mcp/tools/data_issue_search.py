"""Marketplace MCP adapter for data_issue_search."""

from starlette.requests import Request

from app.mcp import navigation, runtime
from app.mcp.navigation import IssueSearchInput, IssueSearchPage
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.transport import documented_tool


@documented_tool(
    mcp,
    annotations={
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def data_issue_search(
    input: IssueSearchInput, request: Request = _HTTP_REQUEST
) -> IssueSearchPage:
    """PURPOSE: Search Data Issues visible under authoritative participant, domain-role and protected-subject policy.
    WHEN TO USE: Discover issue identities before detail investigation; preserve multiple matches rather than guessing.
    INPUTS: optional query, data_domain_id, severity, lifecycle status, or subject_type/subject_id from a checked linked entity. Empty query lists only authorized issues; limit at most 50.
    OUTPUTS: issue IDs, references, titles, lifecycle, severity, accountable domain and version; observation evidence and authorized pagination.
    WORKS WITH: items[].id -> data_issue_get.data_issue_id; repeat with offset=next_offset when has_more and more evidence is required.
    LIMITATIONS: human session required; external-agent credentials are unsupported because no AgentPrincipal issue-participation policy exists. No comments, attachments or mutations. Each result is rechecked. Hidden/missing identity errors are concealed; source references require fresh authorization before reuse."""
    # Invoke checked reads through the existing authenticated execution boundary.
    return await runtime._execute(
        "data_issue_search",
        request,
        lambda db, actor: navigation.search_issues(db, actor, input),
    )
