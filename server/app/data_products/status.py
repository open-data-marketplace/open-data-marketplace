from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.data_products.declaration_errors import declaration_error

if TYPE_CHECKING:
    from app.data_products.model import DataProduct

DataProductStatus = Literal[
    "ideation", "design", "build", "published", "contained", "retired"
]

PRE_PUBLICATION: frozenset[DataProductStatus] = frozenset(
    {"ideation", "design", "build"}
)
STATUS_TRANSITIONS: dict[DataProductStatus, frozenset[DataProductStatus]] = {
    "ideation": frozenset(
        {"ideation", "design", "build", "published", "contained", "retired"}
    ),
    "design": frozenset(
        {"ideation", "design", "build", "published", "contained", "retired"}
    ),
    "build": frozenset(
        {"ideation", "design", "build", "published", "contained", "retired"}
    ),
    "published": frozenset({"published", "contained", "retired"}),
    "contained": frozenset({"contained", "retired"}),
    "retired": frozenset({"retired"}),
}


def has_publication_history(product: DataProduct, db: Session) -> bool:
    # A retired or contained Product cannot shed its published history by changing its label.
    from app.data_products.model import DataProductRelease

    return (
        product.current_published_version is not None
        or db.scalar(
            select(DataProductRelease.id)
            .where(DataProductRelease.data_product_id == product.id)
            .limit(1)
            .with_for_update()
        )
        is not None
    )


def require_status_transition(
    product: DataProduct, requested: DataProductStatus, db: Session
) -> None:
    # Publication history remains authoritative even if a caller supplies a pre-publication label.
    if (
        requested not in STATUS_TRANSITIONS[product.status]
        or requested in PRE_PUBLICATION
        and has_publication_history(product, db)
    ):
        raise declaration_error(
            f"Data Product cannot transition from {product.status} to {requested}",
            "PRODUCT_STATUS_TRANSITION",
            "/status",
            status=409,
        )
