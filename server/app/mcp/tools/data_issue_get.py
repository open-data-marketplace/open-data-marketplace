"""Marketplace MCP adapter for data_issue_get."""

from starlette.requests import Request

from app.mcp import navigation, runtime
from app.mcp.navigation import IssueDetailPage, IssueGetInput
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
async def data_issue_get(
    input: IssueGetInput, request: Request = _HTTP_REQUEST
) -> IssueDetailPage:
    """PURPOSE: Read one authorized Data Issue, recorded impact/root cause/resolution, and bounded typed linked subjects.
    WHEN TO USE: Follow data_issue_search.items[].id or a user-provided identity.
    INPUTS: data_issue_id; offset/limit page subjects while preserving issue ID.
    OUTPUTS: versioned issue facts, lifecycle, typed subjects, observation evidence, completeness and next_offset. Recorded impact is context, not verified business consequences.
    WORKS WITH: subjects where entity_type=asset: entity_id -> data_asset_get.asset_id; data_product -> data_product_get.data_product_id; business_term -> business_term_get.business_term_id; use_case -> use_case_get.use_case_id; source_system -> source_system_get.source_system_id. Reauthorize each traversal; repeat for next_offset.
    LIMITATIONS: human session and authoritative issue read policy required; agents unsupported. No private attachments/comments. Some subject types lack MCP detail readers. Oversize text is explicitly marked. Source identities are not durable receipts; historical conversational disclosure must use existing reauthorized investigation receipts."""
    # Invoke checked reads through the existing authenticated execution boundary.
    return await runtime._execute(
        "data_issue_get",
        request,
        lambda db, actor: navigation.get_issue(db, actor, input),
    )
