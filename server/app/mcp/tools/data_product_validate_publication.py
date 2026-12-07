"""Validate an explicit declaration without creating release evidence or reservations."""

from starlette.requests import Request

from app.data_products import publication_service
from app.data_products.publication_schemas import (
    PublicationRequest,
    PublicationValidation,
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
async def data_product_validate_publication(
    input: PublicationRequest, request: Request = _HTTP_REQUEST
) -> PublicationValidation:
    """Validate pinned ODPS 1.1.0 and Marketplace profile v1, exact authorized Qualified Names, active proposed owner, explicit family/predecessor and version compatibility. Supply data_product_id for adoption/patch/minor or authorized family_id plus predecessor_id for a new major. Returns resolved references, expected_revision/current version, metadata/schema changes, claim/share/retain/unlink actions, warnings and ownership approval requirements. valid is declaration validity, not approval: check ready_to_publish and applies_changes. Agents require this grant and exact-domain publication responsibility. Feed the same declaration/target and expected_revision to data_product_publish after human ownership acknowledgement and explicit confirmation. Previews never reserve Assets and publication revalidates."""
    return await runtime._execute(
        "data_product_validate_publication",
        request,
        lambda db, actor: publication_service.validate_publication(input, db, actor),
    )
