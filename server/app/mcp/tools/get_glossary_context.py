"""Marketplace MCP adapter for glossary_get_context."""

from starlette.requests import Request

from app.mcp import (
    runtime,
    service,
)
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.schemas import (
    GetGlossaryContextInput,
    GlossaryContextResponse,
)
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def get_glossary_context(
    input: GetGlossaryContextInput, request: Request = _HTTP_REQUEST
) -> GlossaryContextResponse:
    """Return curated authorized glossary context without generating definitions."""
    return await runtime._execute(
        "glossary_get_context",
        request,
        lambda db, actor: service.get_glossary_context(
            input.query,
            input.domain_ids,
            input.glossary_ids,
            input.include_related_terms,
            input.include_linked_entities,
            input.limit,
            db,
            actor,
        ),
    )
