"""Bounded immutable release discovery over the checked publication service."""

from starlette.requests import Request

from app.data_products import publication_service
from app.data_products.publication_schemas import (
    ReleaseHistoryPage,
    ReleaseHistoryRequest,
)
from app.mcp import runtime
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.transport import documented_tool


@documented_tool(
    mcp,
    annotations={
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
    },
)
async def data_product_list_releases(
    input: ReleaseHistoryRequest, request: Request = _HTTP_REQUEST
) -> ReleaseHistoryPage:
    """List immutable release summaries for an authorized Data Product, newest first. Obtain data_product_id from data_product_get or data_product_publish. offset/limit provide bounded pagination, at most 50 releases. Returns items with release ID, data_product_id, version, declaration hash, original actor/channel and creation time, plus total/offset/limit. items[].data_product_id and items[].version feed data_product_get_release.input. This history does not imply live membership or runtime compatibility; agents require this explicit read grant and the Product's exact domain."""
    return await runtime._execute(
        "data_product_list_releases",
        request,
        lambda db, actor: publication_service.list_release_history(
            input.data_product_id, db, actor, offset=input.offset, limit=input.limit
        ),
    )
