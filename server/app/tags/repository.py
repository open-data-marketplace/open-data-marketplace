"""Tag storage primitives; callers own authorization and transaction boundaries."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.tags.models import Tag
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
                Tag.name.contains(search.strip(), autoescape=True),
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
