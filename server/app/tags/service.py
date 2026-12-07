"""Manage shared Tag definitions under existing platform administration authority."""

from fastapi import HTTPException
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.service import set_audit_actor
from app.classifications.definitions import ClassificationTargetType
from app.classifications.repository import delete_for_targets
from app.tags import repository
from app.tags.authorization import require_enabled_user, require_tag_management
from app.tags.models import Tag, TagAssignment
from app.tags.schemas import TagCreate, TagPage, TagPatch, TagResponse
from app.users.model import User


def commit(db: Session) -> None:
    # Mutations and audit receipts commit atomically; duplicate conflicts stay deliberate HTTP errors.
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "Tag or assignment conflicts with existing data"
        ) from None


def get_tag(db: Session, actor: User, tag_id: int, *, lock: bool = False) -> Tag:
    # Definition reads are available to enabled catalogue readers, including inactive labels.
    require_enabled_user(actor)
    tag = db.get(Tag, tag_id, with_for_update=lock, populate_existing=True)
    if tag is None:
        raise HTTPException(404, "Tag not found")
    return tag


def list_tags(
    db: Session,
    actor: User,
    search: str,
    is_active: bool | None,
    offset: int,
    limit: int,
) -> TagPage:
    # Definitions are globally shared; assignment visibility is checked separately.
    require_enabled_user(actor)
    items, total = repository.search_tags(db, search, is_active, offset, limit)
    return TagPage(
        items=[TagResponse.model_validate(item) for item in items], total=total
    )


def create_tag(db: Session, actor: User, data: TagCreate) -> Tag:
    # Global vocabulary cannot be created through an ordinary entity editor's assignment rights.
    require_tag_management(actor)
    set_audit_actor(db, actor)
    tag = Tag(**data.model_dump())
    db.add(tag)
    commit(db)
    db.refresh(tag)
    return tag


def update_tag(db: Session, actor: User, tag_id: int, data: TagPatch) -> Tag:
    # Definition locks serialize deactivation with assignment writes without deleting existing links.
    require_tag_management(actor)
    tag = get_tag(db, actor, tag_id, lock=True)
    set_audit_actor(db, actor)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(tag, field, value)
    commit(db)
    db.refresh(tag)
    return tag


def delete_tag(db: Session, actor: User, tag_id: int) -> None:
    # Delete links explicitly so existing audit hooks capture removals before the FK cascade fallback.
    require_tag_management(actor)
    tag = get_tag(db, actor, tag_id, lock=True)
    set_audit_actor(db, actor)
    db.execute(delete(TagAssignment).where(TagAssignment.tag_id == tag_id))
    delete_for_targets(db, ClassificationTargetType.TAG, [tag.id])
    db.delete(tag)
    commit(db)
