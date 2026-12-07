"""Marketplace MCP adapter for source_system_get."""

from starlette.requests import Request

from app.mcp import (
    runtime,
    service,
)
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.schemas import (
    GetSourceSystemInput,
    SourceSystemSearchItem,
)
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def get_source_system(
    input: GetSourceSystemInput, request: Request = _HTTP_REQUEST
) -> SourceSystemSearchItem:
    """Read a Source system by source_system_id across all domains. Returns descriptive metadata, Application owner, active state and recorded Asset count. Never returns connections, passwords or synchronization secrets and does not scan the source."""
    # Source-system metadata is separated from its administrator-only connection workflow.
    return await runtime._execute(
        "source_system_get",
        request,
        lambda db, _actor: service.get_source_system(input.source_system_id, db),
    )
