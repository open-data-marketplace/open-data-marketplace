"""Publish through the shared family, version and authenticated actor boundary."""

from starlette.requests import Request

from app.data_products import publication_service
from app.data_products.publication_schemas import PublishRequest, ReleaseResponse
from app.mcp import runtime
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
async def data_product_publish(
    input: PublishRequest, request: Request = _HTTP_REQUEST
) -> ReleaseResponse:
    """Publish an immutable Data Product release after explicit confirmation. Feed the declaration, target, expected_current_version and expected_revision from data_product_validate_publication; publication rechecks authority, approval, compatibility and claims atomically. New major requires authorized family_id and published immediate predecessor_id. Agents need this grant and exact-domain publication responsibility; nomination additionally needs nominate_owner. Returns original immutable evidence and authenticated actor/channel on an identical authorized retry; reused versions with different content conflict. data_product_id/version feed data_product_get_release; data_product_id feeds data_product_list_releases. No platform mutation, access provisioning, certification or contract migration."""
    return await runtime._execute(
        "data_product_publish",
        request,
        lambda db, actor: publication_service.publish(input, db, actor, channel="mcp"),
    )
