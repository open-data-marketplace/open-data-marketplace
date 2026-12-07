"""Authorize entity Tag changes and return visibility-filtered assignment pages."""

from fastapi import HTTPException
from sqlalchemy import func, select, union_all
from sqlalchemy.orm import Session

from app.audit.service import set_audit_actor
from app.business_terms.models.term import BusinessTerm
from app.critical_data_elements.model import CriticalDataElement
from app.tags.authorization import authorize_tag_assignment, require_enabled_user
from app.tags.entity_types import TagEntityType
from app.tags.models import Tag, TagAssignment
from app.tags.schemas import (
    AssignedEntity,
    AssignmentPage,
    TagAssignmentsUpdate,
    TagPage,
    TagResponse,
)
from app.tags.service import commit, get_tag
from app.tags.targets import TARGET_MODELS, visible_targets
from app.users.model import User


def entity_tags(
    db: Session,
    actor: User,
    entity_type: TagEntityType,
    entity_id: int,
    offset: int,
    limit: int,
) -> TagPage:
    # One joined page query serves all labels; inactive definitions remain visible on existing links.
    authorize_tag_assignment(db, actor, entity_type, entity_id, "read")
    statement = (
        select(Tag)
        .join(TagAssignment, TagAssignment.tag_id == Tag.id)
        .where(
            TagAssignment.entity_type == entity_type.value,
            TagAssignment.entity_id == entity_id,
        )
    )
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    items = db.scalars(statement.order_by(Tag.name, Tag.id).offset(offset).limit(limit))
    return TagPage(
        items=[TagResponse.model_validate(item) for item in items], total=total
    )


def assign_tag(
    db: Session, actor: User, entity_type: TagEntityType, entity_id: int, tag_id: int
) -> TagAssignment:
    # Target and definition locks coordinate with deletion and deactivation in the same transaction.
    authorize_tag_assignment(db, actor, entity_type, entity_id, "assign")
    tag = get_tag(db, actor, tag_id, lock=True)
    if not tag.is_active:
        raise HTTPException(409, "Inactive tags cannot be assigned")
    if (
        db.scalar(
            select(TagAssignment.id).where(
                TagAssignment.tag_id == tag_id,
                TagAssignment.entity_type == entity_type.value,
                TagAssignment.entity_id == entity_id,
            )
        )
        is not None
    ):
        raise HTTPException(409, "Tag is already assigned to this entity")
    set_audit_actor(db, actor)
    assignment = TagAssignment(
        tag_id=tag_id,
        entity_type=entity_type.value,
        entity_id=entity_id,
        assigned_by=actor.id,
    )
    db.add(assignment)
    commit(db)
    db.refresh(assignment)
    return assignment


def remove_tag(
    db: Session, actor: User, entity_type: TagEntityType, entity_id: int, tag_id: int
) -> None:
    # Removal uses the same entity authority as assignment, including inactive Tag links.
    authorize_tag_assignment(db, actor, entity_type, entity_id, "remove")
    get_tag(db, actor, tag_id, lock=True)
    assignment = db.scalar(
        select(TagAssignment)
        .where(
            TagAssignment.tag_id == tag_id,
            TagAssignment.entity_type == entity_type.value,
            TagAssignment.entity_id == entity_id,
        )
        .with_for_update()
    )
    if assignment is None:
        raise HTTPException(404, "Tag assignment not found")
    set_audit_actor(db, actor)
    db.delete(assignment)
    commit(db)


def assigned_entities(
    db: Session, actor: User, tag_id: int, offset: int, limit: int
) -> AssignmentPage:
    # SQL visibility and existence checks precede counts and pagination across all registered target types.
    require_enabled_user(actor)
    get_tag(db, actor, tag_id)
    statements = []
    for entity_type, model in TARGET_MODELS.items():
        # Designations display their canonical Business Term, never a duplicated CDE name.
        name = (
            BusinessTerm.name if issubclass(model, CriticalDataElement) else model.name
        )
        statement = select(
            TagAssignment.id,
            TagAssignment.tag_id,
            TagAssignment.entity_type,
            TagAssignment.entity_id,
            TagAssignment.assigned_by,
            TagAssignment.created_at,
            name.label("name"),
        ).join(model, model.id == TagAssignment.entity_id)
        if issubclass(model, CriticalDataElement):
            statement = statement.join(
                BusinessTerm, BusinessTerm.id == CriticalDataElement.business_term_id
            )
        statements.append(
            statement.where(
                TagAssignment.tag_id == tag_id,
                TagAssignment.entity_type == entity_type.value,
                model.id.in_(
                    visible_targets(entity_type, actor, include_archived=False)
                ),
            )
        )
    # Combine only existing readable targets, then count and page that same visible set.
    visible = union_all(*statements).subquery()
    total = db.scalar(select(func.count()).select_from(visible)) or 0
    rows = db.execute(
        select(visible)
        .order_by(visible.c.entity_type, visible.c.entity_id)
        .offset(offset)
        .limit(limit)
    ).mappings()
    return AssignmentPage(
        items=[AssignedEntity.model_validate(dict(row)) for row in rows], total=total
    )


def update_assignments(
    db: Session,
    actor: User,
    entity_type: TagEntityType,
    entity_id: int,
    data: TagAssignmentsUpdate,
) -> TagPage:
    # Serialize the reviewed selection with target deletion and competing assignment sessions.
    authorize_tag_assignment(db, actor, entity_type, entity_id, "assign")
    desired, expected = set(data.tag_ids), set(data.expected_tag_ids)
    # Lock definitions before links, matching global Tag deletion's lock order.
    tags = list(
        db.scalars(
            select(Tag)
            .where(Tag.id.in_(desired | expected))
            .order_by(Tag.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    links = list(
        db.scalars(
            select(TagAssignment)
            .where(
                TagAssignment.entity_type == entity_type.value,
                TagAssignment.entity_id == entity_id,
            )
            .with_for_update()
        )
    )
    current = {link.tag_id for link in links}
    if current != expected:
        raise HTTPException(
            409, "Tags changed since this dialog opened. Reload the tags and try again."
        )
    definitions = {tag.id: tag for tag in tags}
    if desired - definitions.keys():
        raise HTTPException(
            409, "A selected tag is no longer available. Reload the tags and try again."
        )
    if any(not definitions[tag_id].is_active for tag_id in desired - current):
        raise HTTPException(409, "Inactive tags cannot be assigned")
    # Validate every change before any write; inactive existing links may be retained or removed.
    set_audit_actor(db, actor)
    for link in links:
        if link.tag_id not in desired:
            db.delete(link)
    for tag_id in sorted(desired - current):
        db.add(
            TagAssignment(
                tag_id=tag_id,
                entity_type=entity_type.value,
                entity_id=entity_id,
                assigned_by=actor.id,
            )
        )
    commit(db)
    selected = sorted(
        (definitions[tag_id] for tag_id in desired), key=lambda tag: (tag.name, tag.id)
    )
    return TagPage(
        items=[TagResponse.model_validate(tag) for tag in selected], total=len(selected)
    )
