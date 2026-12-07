"""Nominate an owner through the existing acknowledgement lifecycle."""

from starlette.requests import Request

from app.data_products import publication_service
from app.data_products.publication_schemas import PublishRequest
from app.data_products.schemas import DataProductResponse
from app.mcp import runtime
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.transport import documented_tool


@documented_tool(
    mcp,
    annotations={
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
    },
)
async def data_product_create_publication_draft(
    input: PublishRequest, request: Request = _HTTP_REQUEST
) -> DataProductResponse:
    """Create a new independent programmatic Product from an explicit ODPS/profile declaration, confirmed=true, with no target family/Product IDs. It is unpublished and establishes no immutable release. Use when an independent publisher must nominate a human owner before publication. Human owner must acknowledge via My tasks; then data_product_publish.input.data_product_id receives the returned id, using the same declaration for adoption. Agents require draft, publish and nominate_owner grants plus exact-domain Lead Data Steward and Source System scope. No auto approval, contract change or provisioning. Not idempotent; after uncertain success inspect the family/Product before retrying."""
    return await runtime._execute(
        "data_product_create_publication_draft",
        request,
        lambda db, actor: publication_service.create_draft(input, db, actor),
    )
