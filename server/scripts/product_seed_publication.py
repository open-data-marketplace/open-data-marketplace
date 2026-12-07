"""Check immutable seed versions without creating releases or changing catalogue state."""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.data_products import publication_service
from app.data_products.model import DataProduct, DataProductRelease
from app.data_products.publication_schemas import PublicationRequest
from app.data_products.release_compatibility import snapshot_asset_ids
from app.data_products.schemas import DataProductWrite
from app.users.model import User


def verify_published_seed(
    product: DataProduct,
    expected: DataProductWrite,
    asset_ids: list[int],
    db: Session,
    actor: User,
) -> None:
    """An unchanged seed reuses evidence; changed immutable definitions require operator review."""
    release = db.scalar(
        select(DataProductRelease).where(
            DataProductRelease.data_product_id == product.id,
            DataProductRelease.version == product.current_published_version,
        )
    )
    fields = (
        "name",
        "definition",
        "type",
        "update_frequency",
        "data_product_owner_id",
        "domain_id",
    )
    if (
        release is None
        or product.environment != "catalog"
        or any(getattr(product, field) != getattr(expected, field) for field in fields)
        or snapshot_asset_ids(release.schema_snapshot) != set(asset_ids)
    ):
        raise RuntimeError(
            f"Seed definition conflicts with immutable Product {product.id} "
            f"version {product.current_published_version}; use the explicit development "
            "reset/reseed workflow or review the definition. No release was overwritten."
        )
    try:
        publication_service.validate_publication(
            PublicationRequest(
                declaration=release.original_submitted_yaml or release.declaration,
                data_product_id=product.id,
            ),
            db,
            actor,
        )
    except HTTPException as exc:
        raise RuntimeError(
            f"Seed Product {product.id} has invalid publication dependencies "
            f"(HTTP {exc.status_code}); repair them before rerunning."
        ) from exc
