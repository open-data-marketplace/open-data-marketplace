"""Marketplace MCP adapter for data_product_execute_access_request."""

from starlette.requests import Request

from app.data_use_contracts.access_request_schemas import (
    AccessRequestResult,
    RequestDataProductAccessInput,
)
from app.mcp import (
    runtime,
    service,
)
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.transport import documented_tool


@documented_tool(
    mcp,
    annotations={
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": True,
    },
)
async def request_data_product_access(
    input: RequestDataProductAccessInput, request: Request = _HTTP_REQUEST
) -> AccessRequestResult:
    """Prepare a governed access request with a stable UUID request_key and existing contract information. Show the saved scope, purpose, dates and owners to the requester. Only after explicit requester confirmation call action=submit, confirmed=true with that same key and no information. Retries must reuse the key; never invent a new key after uncertain submission. Returns the existing contract on replay. Submission starts owner approval and never provisions source-system access."""
    return await runtime._execute(
        "data_product_execute_access_request",
        request,
        lambda db, actor: service.request_data_product_access(input, db, actor),
        action=input.action,
    )
