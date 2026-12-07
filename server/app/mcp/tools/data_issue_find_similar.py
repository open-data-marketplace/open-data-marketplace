"""Marketplace MCP adapter for data_issue_find_similar."""

from starlette.requests import Request

from app.data_issues.similarity import (
    SimilarIssueInput,
    SimilarIssuePage,
    find_similar_issues,
)
from app.mcp import navigation, runtime
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.transport import documented_tool
from app.semantic_index.retrieval.vector import VectorCandidateRetriever


@documented_tool(
    mcp,
    annotations={
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def data_issue_find_similar(
    input: SimilarIssueInput, request: Request = _HTTP_REQUEST
) -> SimilarIssuePage:
    """PURPOSE: Find semantically and contextually similar Data Issues, including Closed issues whose recorded Resolution may be reusable.
    WHEN TO USE: Before reporting or triaging a concern, to spot earlier look-alikes, recurring problems and proven fixes. Similar is not duplicate: review each match before treating it as one.
    INPUTS: issue_id (existing issue) and/or description (free text; supplementary when issue_id is also given), optional title, observed_outcome, expected_outcome, business_impact, category, quality_dimension, data_domain_id, subject_type with subject_id, statuses, include_closed (default true), limit (default 5, at most 20) and minimum_score (default 0.4).
    OUTPUTS: ranked items with ID, reference, title, bounded description, lifecycle, category, severity, priority, Data Domain, primary subject, similarity_score (0-1 semantic cosine), similarity_label (Very similar from 0.80, Similar from 0.65, otherwise Possibly related), deterministic match_reasons, and for Closed issues resolution_summary, closure_outcome and resolved_at; plus query_summary, returned_count, summary, truncated and warnings.
    WORKS WITH: items[].id -> data_issue_get.data_issue_id; data_issue_search for keyword lookup; data_issue_create after reviewing whether an existing concern covers the report.
    WORKFLOW GUIDANCE: if truncated=true, narrow data_domain_id or statuses and retry, or use data_issue_search; an empty bounded search does not establish absence.
    LIMITATIONS: human session required; external-agent credentials are unsupported. Only issues visible to the caller are returned and the source issue is never returned as its own match. At most 100 semantic candidates are considered before current visibility and remaining filters; reaching that limit sets truncated=true with a warning even for empty results. Results come from the semantic index and may lag very recent edits. If the semantic index is unavailable the tool fails with a retryable error rather than returning an empty list. Scores are a ranking aid, not a duplicate decision."""
    # The mounted MCP app shares the parent runtime; isolated MCP deployments may provide their own services.
    state = getattr(request.app.state, "marketplace_state", request.app.state)
    retriever = VectorCandidateRetriever(
        getattr(state, "embedding_service", None),
        getattr(state, "semantic_vector_store", None),
    )
    # Issue visibility stays in SQL; only the embedding search rejoins the application's event loop.
    return await runtime._execute(
        "data_issue_find_similar",
        request,
        lambda db, actor: find_similar_issues(
            db, navigation._human(actor), input, retriever
        ),
    )
