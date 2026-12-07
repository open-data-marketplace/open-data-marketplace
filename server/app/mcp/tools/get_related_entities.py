"""Marketplace MCP adapter for data_management_list_related_entities."""

from starlette.requests import Request

from app.mcp import (
    runtime,
    service,
)
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.schemas import (
    GetRelatedEntitiesInput,
    RelatedEntitiesResponse,
)
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def get_related_entities(
    input: GetRelatedEntitiesInput, request: Request = _HTTP_REQUEST
) -> RelatedEntitiesResponse:
    """Traverse represented Marketplace relationships within validated limits."""
    return await runtime._execute(
        "data_management_list_related_entities",
        request,
        lambda db, actor: service.get_related_entities(
            input.entity_type,
            input.entity_id,
            input.target_entity_types,
            input.relationship_types,
            input.direction,
            input.max_depth,
            input.max_entities,
            input.max_relationships,
            db,
            actor,
        ),
    )
