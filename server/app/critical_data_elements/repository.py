"""Authorization-aware CDE queries and non-committing persistence primitives."""

from datetime import UTC, datetime

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session, joinedload

from app.assets.model import Asset
from app.business_terms.models.term import BusinessTerm
from app.critical_data_elements.model import CriticalDataElement as CDE
from app.critical_data_elements.schemas import CDEFilters
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductBusinessTerm,
)
from app.glossaries.model import Glossary
from app.glossaries.repository import restrict_to_visible
from app.users.model import User


def visible(actor: User) -> Select:
    # Counts and rows share the actual Business Term glossary visibility predicate.
    return restrict_to_visible(
        select(CDE)
        .join(BusinessTerm)
        .join(Glossary, Glossary.id == BusinessTerm.glossary_id),
        actor,
    )


def get(db: Session, actor: User, identity: int, *, lock: bool = False) -> CDE | None:
    # Lock the visible governance record without nullable summary joins; refresh its reviewed version.
    statement = visible(actor).where(CDE.id == identity)
    if lock:
        statement = statement.with_for_update().execution_options(
            populate_existing=True
        )
    else:
        statement = statement.options(
            joinedload(CDE.business_term), joinedload(CDE.data_domain)
        )
    return db.scalar(statement)


def list_designations(
    db: Session, actor: User, filters: CDEFilters, offset: int, limit: int
) -> tuple[list[CDE], int]:
    # Optional filters apply before counting/pagination; NULL enterprise scope is an explicit predicate.
    statement = visible(actor)
    for name, value in filters.model_dump(
        exclude_none=True, exclude={"offset", "limit", "sort"}
    ).items():
        if name == "search":
            statement = statement.where(
                BusinessTerm.name.icontains(value, autoescape=True)
            )
        elif name == "data_domain_ids":
            # Empty choices keep All domains; selected IDs never imply enterprise scope.
            if value:
                statement = statement.where(CDE.data_domain_id.in_(value))
        elif name == "due_for_review":
            if value:
                statement = statement.where(
                    CDE.review_date <= datetime.now(UTC).date(), CDE.status != "RETIRED"
                )
        elif name == "enterprise_only":
            statement = statement.where(
                CDE.data_domain_id.is_(None)
                if value
                else CDE.data_domain_id.is_not(None)
            )
        elif name == "review_date_from":
            statement = statement.where(CDE.review_date >= value)
        elif name == "review_date_to":
            statement = statement.where(CDE.review_date <= value)
        else:
            statement = statement.where(getattr(CDE, name) == value)
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    ordering = {
        "updated": CDE.updated_at.desc(),
        "name-asc": BusinessTerm.name.asc(),
        "name-desc": BusinessTerm.name.desc(),
    }
    order = (
        [CDE.review_date.is_(None), CDE.review_date.asc()]
        if filters.sort == "review"
        else [ordering[filters.sort]]
    )
    rows = list(
        db.scalars(
            statement.options(
                joinedload(CDE.business_term), joinedload(CDE.data_domain)
            )
            .order_by(*order, CDE.id.desc())
            .offset(offset)
            .limit(limit)
        )
    )
    return rows, total


def insert(db: Session, row: CDE) -> None:
    # The database resolves concurrent duplicate-scope races inside the service transaction.
    db.add(row)
    db.flush()


def related_asset_pairs() -> Select:
    # Keep this legacy Product-derived path distinct from explicit Term-Asset coverage mappings.
    return (
        select(
            DataProductBusinessTerm.business_term_id.label("term_id"),
            Asset.id.label("asset_id"),
        )
        .select_from(Asset)
        .join(DataProductAsset, DataProductAsset.asset_id == Asset.id)
        .join(DataProduct, DataProduct.id == DataProductAsset.data_product_id)
        .join(
            DataProductBusinessTerm,
            DataProductBusinessTerm.data_product_id == DataProduct.id,
        )
        .where(
            DataProductBusinessTerm.state == "published",
            DataProduct.status == "published",
            Asset.status != "archived",
        )
        .distinct()
    )


def related_assets(db: Session, term_id: int, offset: int, limit: int) -> list[Asset]:
    # Keep the existing read-only relationship endpoint aligned with classification resolution.
    pairs = (
        related_asset_pairs()
        .where(DataProductBusinessTerm.business_term_id == term_id)
        .subquery()
    )
    statement = select(Asset).where(Asset.id.in_(select(pairs.c.asset_id)))
    return list(db.scalars(statement.order_by(Asset.id).offset(offset).limit(limit)))
