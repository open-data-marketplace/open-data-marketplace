"""Tag storage primitives; callers own authorization and transaction boundaries."""

from sqlalchemy import Select, distinct, func, or_, select, type_coerce
from sqlalchemy.orm import Session

from app.core.database.types import CaseInsensitiveString
from app.tags.models import Tag, TagAssignment
from app.tags.schemas import TagOverviewItem, TagOverviewPage, TagOverviewSort
from app.tags.validation import normalize_slug


def get_tag(db: Session, tag_id: int) -> Tag | None:
    # Resolve a reusable Tag by its stable identity.
    return db.get(Tag, tag_id)


def get_tag_by_slug(db: Session, slug: str) -> Tag | None:
    # Match the same normalized identity used by Tag writes.
    return db.scalar(select(Tag).where(Tag.slug == normalize_slug(slug)))


def insert_tag(db: Session, tag: Tag) -> None:
    # Flush integrity checks while leaving commit and rollback to the caller.
    db.add(tag)
    db.flush()


def search_tags(
    db: Session, search: str, is_active: bool | None, offset: int, limit: int
) -> tuple[list[Tag], int]:
    # Reuse one predicate for the page and its count, with literal wildcard search.
    from sqlalchemy import func, or_

    conditions = []
    if search.strip():
        conditions.append(
            or_(
                Tag.name.icontains(search.strip(), autoescape=True),
                Tag.slug.contains(search.strip(), autoescape=True),
                Tag.description.contains(search.strip(), autoescape=True),
            )
        )
    if is_active is not None:
        conditions.append(Tag.is_active.is_(is_active))
    total = db.scalar(select(func.count()).select_from(Tag).where(*conditions)) or 0
    items = list(
        db.scalars(
            select(Tag)
            .where(*conditions)
            .order_by(Tag.name, Tag.id)
            .offset(offset)
            .limit(limit)
        )
    )
    return items, total


def tag_overview(
    db: Session,
    tags: Select,
    asset_ids: Select,
    search: str,
    sort: TagOverviewSort,
    offset: int,
    limit: int,
    *,
    include_inactive: bool = False,
) -> TagOverviewPage:
    # Discovery excludes inactive definitions unless the administrator catalogue requests them.
    if not include_inactive:
        tags = tags.where(Tag.is_active.is_(True))
    # Search display names, canonical keys and descriptions before counting or paging.
    if term := search.strip():
        display_name = type_coerce(
            func.replace(Tag.name, "_", " "), CaseInsensitiveString()
        )
        tags = tags.where(
            or_(
                display_name.icontains(term, autoescape=True),
                Tag.name.icontains(term, autoescape=True),
                Tag.description.icontains(term, autoescape=True),
            )
        )
    matching = tags.subquery()
    total = db.scalar(select(func.count()).select_from(matching)) or 0
    # Match Tag detail discovery and count an Asset once across manual and scanned links.
    assignments = (
        select(
            TagAssignment.tag_id,
            func.count(distinct(TagAssignment.entity_id)).label("asset_count"),
        )
        .join(matching, matching.c.id == TagAssignment.tag_id)
        .where(
            TagAssignment.entity_type == "data_asset",
            TagAssignment.entity_id.in_(asset_ids),
        )
        .group_by(TagAssignment.tag_id)
        .subquery()
    )
    count = func.coalesce(assignments.c.asset_count, 0).label("asset_count")
    name = func.replace(matching.c.name, "_", " ")
    order = {
        "name": name.asc(),
        "-name": name.desc(),
        "asset_count": count.asc(),
        "-asset_count": count.desc(),
    }
    rows = db.execute(
        select(
            matching.c.id,
            matching.c.name,
            matching.c.description,
            matching.c.color,
            matching.c.is_active,
            count,
        )
        .outerjoin(assignments, assignments.c.tag_id == matching.c.id)
        .order_by(order[sort], name, matching.c.id)
        .offset(offset)
        .limit(limit)
    ).mappings()
    return TagOverviewPage(
        items=[TagOverviewItem.model_validate(row) for row in rows], total=total
    )
