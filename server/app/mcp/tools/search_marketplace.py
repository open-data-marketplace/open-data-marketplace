"""Marketplace MCP adapter for data_management_search."""

from starlette.requests import Request

from app.mcp import (
    marketplace_search,
    runtime,
)
from app.mcp.marketplace_search import SearchMarketplaceInput, SearchMarketplaceResponse
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def search_marketplace(
    input: SearchMarketplaceInput, request: Request = _HTTP_REQUEST
) -> SearchMarketplaceResponse:
    """Read-only metadata discovery across ALL domains, independent of caller domain assignments. Search data products, use cases, domains, data assets, users, glossaries, business terms, critical data elements, published logical models/entities/attributes and latest-version business rules. Logical concept links include the containing Model; Rule summaries include code, version and lifecycle. CDEs retain Business Term read visibility; external agents only see their assigned designation domain and readable public Terms, excluding enterprise CDEs. Indexed products/use cases/terms support semantic plus keyword retrieval; other types use keyword matching. Returns descriptive summaries, IDs, links, evidence and bounded pagination; no passwords, tokens or connection secrets. A match does not grant detail, lineage or write permission. Inspect coverage/degraded warnings and candidate_limit_reached; narrow queries for exhaustive follow-up."""
    # The mounted MCP app shares the parent runtime; isolated MCP deployments may provide their own services.
    state = getattr(request.app.state, "marketplace_state", request.app.state)
    # Authentication releases its checkout before independent keyword/vector sessions begin.
    return await runtime._execute_independent_read(
        "data_management_search",
        request,
        lambda actor: marketplace_search.search(
            input,
            actor,
            getattr(state, "embedding_service", None),
            getattr(state, "semantic_vector_store", None),
        ),
    )
