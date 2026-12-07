"""Marketplace MCP adapter for data_product_list_access_requests."""

from starlette.requests import Request

from app.mcp import (
    access_status,
    runtime,
)
from app.mcp.access_status import (
    AccessRequestStatusResponse,
    GetAccessRequestStatusInput,
)
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.transport import documented_tool


@documented_tool(mcp, annotations={"readOnlyHint": True, "destructiveHint": False})
async def get_access_request_status(
    input: GetAccessRequestStatusInput, request: Request = _HTTP_REQUEST
) -> AccessRequestStatusResponse:
    """List your own submitted access requests and approval decisions, or retrieve one by contract_id. Identity comes from authentication; administrators and approvers see only requests they submitted. Independent agents see only their own agent-attributed requests, never the credential issuer’s history. This never approves or provisions access. Prepared, unsubmitted reviews are excluded."""
    return await runtime._execute(
        "data_product_list_access_requests",
        request,
        lambda db, actor: access_status.get_access_request_status(input, db, actor),
    )
