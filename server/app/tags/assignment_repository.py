"""Assignment storage and transactional catalogue deletion cleanup."""

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.tags.entity_types import validate_entity_type
from app.tags.models import TagAssignment


def insert_assignment(db: Session, assignment: TagAssignment) -> None:
    # The caller must first verify target existence and authority in its transaction.
    db.add(assignment)
    db.flush()


def list_for_entity(
    db: Session, entity_type: str, entity_id: int
) -> list[TagAssignment]:
    # Use both identity parts because catalogue tables can reuse numeric IDs.
    return list(
        db.scalars(
            select(TagAssignment)
            .where(
                TagAssignment.entity_type == validate_entity_type(entity_type),
                TagAssignment.entity_id == entity_id,
            )
            .order_by(TagAssignment.id)
        )
    )


def delete_for_entity(db: Session, entity_type: str, entity_id: int) -> None:
    # Future entity deletion workflows can clean links within their own transaction.
    db.execute(
        delete(TagAssignment).where(
            TagAssignment.entity_type == validate_entity_type(entity_type),
            TagAssignment.entity_id == entity_id,
        )
    )


def delete_for_entities(db: Session, entity_type: str, entity_ids: list[int]) -> None:
    # Lock targets before cleanup so concurrent assignment cannot race entity deletion.
    from app.tags.entity_types import TagEntityType
    from app.tags.targets import TARGET_MODELS

    model = TARGET_MODELS[TagEntityType(entity_type)]
    if not entity_ids:
        return
    identities = list(
        db.scalars(
            select(model.id)
            .where(model.id.in_(entity_ids))
            .order_by(model.id)
            .with_for_update()
        )
    )
    if identities:
        db.execute(
            delete(TagAssignment).where(
                TagAssignment.entity_type == entity_type,
                TagAssignment.entity_id.in_(identities),
            )
        )
