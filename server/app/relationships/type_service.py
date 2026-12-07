"""Application rules for glossary-local relationship types.

A type belongs to one glossary and is managed by that glossary's owner or an
admin (the existing glossary authorization). Types are retired, never deleted.
"""

from datetime import UTC, datetime
from typing import Literal

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import app.glossaries.repository as glossary_repository
import app.glossaries.service as glossary_service
from app.audit.service import set_audit_actor
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contributions import require_resource_contribution
from app.core.database.errors import sqlstate
from app.core.database.row_version import check_row_version
from app.glossaries.model import Glossary
from app.relationships import repository
from app.relationships.models.relationship_type import RelationshipType
from app.relationships.schemas import (
    RelationshipTypeCreate,
    RelationshipTypeUpdate,
    StarterRelationshipResponse,
    StarterRelationshipResult,
)
from app.semantic_index.indexing import catalogue
from app.users.model import User

STARTER_TYPES = (
    RelationshipTypeCreate(
        key="is_a",
        label="is a kind of",
        inverse_label="has subtype",
        description="Indicates that the subject is a subtype or specialization of the object.",
        hierarchical=True,
        acyclic=True,
        allow_self=False,
    ),
    RelationshipTypeCreate(
        key="part_of",
        label="is part of",
        inverse_label="has part",
        description="Indicates that the subject is a constituent part of the object.",
        hierarchical=True,
        acyclic=True,
        allow_self=False,
    ),
    RelationshipTypeCreate(
        key="derived_from",
        label="is derived from",
        inverse_label="is source of",
        description="Indicates that the subject originates from or is based on the object.",
        hierarchical=False,
        acyclic=False,
        allow_self=False,
    ),
    RelationshipTypeCreate(
        key="related_to",
        label="is related to",
        inverse_label="is related to",
        description="Indicates a general association between the subject and the object.",
        hierarchical=False,
        acyclic=False,
        allow_self=False,
    ),
)


def etag_for(relationship_type: RelationshipType) -> str:
    return f'"{relationship_type.row_version}"'


def _commit(db: Session, detail: str) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail=detail) from None


def _manageable_glossary(
    db: Session, glossary_id: int, actor: User, *, lock: bool = False
) -> Glossary:
    glossary = glossary_service.get_readable_glossary(db, glossary_id, actor)
    if lock:
        glossary = glossary_repository.get_glossary(db, glossary_id, lock=True)
        if glossary is None:
            raise HTTPException(status_code=404, detail="Glossary not found")
        db.refresh(glossary)
    glossary_service.require_manage(db, glossary, actor)
    if lock:
        require_resource_contribution(db, actor, glossary, CA.RELATIONSHIPS)
    return glossary


def _locked_type(db: Session, glossary_id: int, type_id: int) -> RelationshipType:
    relationship_type = repository.get_type_in_glossary(
        db, glossary_id, type_id, lock=True
    )
    if relationship_type is None:
        raise HTTPException(status_code=404, detail="Relationship type not found")
    return relationship_type


def list_types(
    db: Session, glossary_id: int, actor: User, include_retired: bool
) -> list[RelationshipType]:
    glossary_service.get_readable_glossary(db, glossary_id, actor)
    return repository.list_types(db, glossary_id, include_retired)


def get_type(
    db: Session, glossary_id: int, type_id: int, actor: User
) -> RelationshipType:
    glossary_service.get_readable_glossary(db, glossary_id, actor)
    relationship_type = repository.get_type_in_glossary(db, glossary_id, type_id)
    if relationship_type is None:
        raise HTTPException(status_code=404, detail="Relationship type not found")
    return relationship_type


def create_type(
    db: Session,
    glossary_id: int,
    data: RelationshipTypeCreate,
    actor: User,
    *,
    commit: bool = True,
) -> RelationshipType:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    _manageable_glossary(db, glossary_id, actor, lock=True)
    relationship_type = RelationshipType(
        glossary_id=glossary_id,
        key=data.key,
        label=data.label,
        description=data.description,
        inverse_label=data.inverse_label,
        hierarchical=data.hierarchical,
        acyclic=data.acyclic,
        allow_self=data.allow_self,
        created_by_id=actor.id,
        updated_by_id=actor.id,
    )
    db.add(relationship_type)
    if commit:
        _commit(db, "A relationship type with this key already exists in the glossary")
        db.refresh(relationship_type)
    else:
        db.flush()
    return relationship_type


def starter_definitions(
    db: Session, glossary_id: int, actor: User
) -> tuple[RelationshipTypeCreate, ...]:
    _manageable_glossary(db, glossary_id, actor)
    return STARTER_TYPES


def add_starter_types(
    db: Session, glossary_id: int, actor: User, *, commit: bool = True
) -> StarterRelationshipResponse:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    _manageable_glossary(db, glossary_id, actor)
    try:
        # Serialize kits per glossary; locking reads bypass an older MySQL snapshot.
        _manageable_glossary(db, glossary_id, actor, lock=True)
        existing = {
            item.key: item
            for item in repository.list_types(db, glossary_id, True, lock=True)
        }
        results: list[StarterRelationshipResult] = []
        for definition in STARTER_TYPES:
            relationship_type = existing.get(definition.key)
            outcome: Literal["created", "existing_active", "existing_retired"] = (
                "existing_active"
            )
            if relationship_type is None:
                try:
                    with db.begin_nested():
                        relationship_type = create_type(
                            db, glossary_id, definition, actor, commit=False
                        )
                    outcome = "created"
                except IntegrityError as error:
                    # Recover only the expected key conflict, not other constraints.
                    if (
                        sqlstate(error) != "23505"
                        or getattr(
                            getattr(error.orig, "diag", None), "constraint_name", None
                        )
                        != "uq_relationship_type_key"
                    ):
                        raise
                    relationship_type = repository.get_type_by_key(
                        db, glossary_id, definition.key
                    )
                    if relationship_type is None:
                        raise
            if outcome != "created" and relationship_type.state == "retired":
                outcome = "existing_retired"
            results.append(
                StarterRelationshipResult(
                    key=definition.key,
                    relationship_type_id=relationship_type.id,
                    outcome=outcome,
                )
            )
        created = sum(item.outcome == "created" for item in results)
        response = StarterRelationshipResponse(
            results=results, created_count=created, skipped_count=len(results) - created
        )
        if commit:
            db.commit()
        return response
    except Exception:
        db.rollback()
        raise


def update_type(
    db: Session,
    glossary_id: int,
    type_id: int,
    data: RelationshipTypeUpdate,
    actor: User,
    expected_version: int | None,
) -> RelationshipType:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    _manageable_glossary(db, glossary_id, actor)
    relationship_type = _locked_type(db, glossary_id, type_id)
    check_row_version(
        relationship_type.row_version, expected_version, "relationship type"
    )
    rules_changed = (
        relationship_type.hierarchical != data.hierarchical
        or relationship_type.acyclic != data.acyclic
        or relationship_type.allow_self != data.allow_self
    )
    # Changing constraint flags could invalidate assertions that already exist.
    if rules_changed and repository.count_assertions_of_type(db, type_id) > 0:
        raise HTTPException(
            status_code=409,
            detail="Constraint settings cannot change once assertions use the type",
        )
    relationship_type.label = data.label
    relationship_type.description = data.description
    relationship_type.inverse_label = data.inverse_label
    relationship_type.hierarchical = data.hierarchical
    relationship_type.acyclic = data.acyclic
    relationship_type.allow_self = data.allow_self
    relationship_type.updated_by_id = actor.id
    relationship_type.updater_application_id = None
    relationship_type.row_version += 1
    catalogue.relationship_type_changed(db, relationship_type.id)
    _commit(db, "Relationship type could not be saved")
    db.refresh(relationship_type)
    return relationship_type


def set_retired(
    db: Session,
    glossary_id: int,
    type_id: int,
    retired: bool,
    actor: User,
    expected_version: int | None,
) -> RelationshipType:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    _manageable_glossary(db, glossary_id, actor)
    relationship_type = _locked_type(db, glossary_id, type_id)
    check_row_version(
        relationship_type.row_version, expected_version, "relationship type"
    )
    relationship_type.state = "retired" if retired else "active"
    relationship_type.retired_at = (
        datetime.now(UTC).replace(tzinfo=None) if retired else None
    )
    relationship_type.retired_by_id = actor.id if retired else None
    relationship_type.updated_by_id = actor.id
    relationship_type.updater_application_id = None
    relationship_type.row_version += 1
    catalogue.relationship_type_changed(db, relationship_type.id)
    _commit(db, "Relationship type could not be saved")
    db.refresh(relationship_type)
    return relationship_type
