"""Application rules for typed, directed term relationships.

A relationship is a subject - predicate - object assertion between stable
``business_term.id`` values. It is owned by the subject's glossary and is part
of the subject's reviewed content:

* Every change is first a *proposal* carried by the subject's working revision
  (created on demand). Nothing becomes visible to readers until that exact
  revision is published, which is done by ``relationship_lifecycle``.
* Published assertions remain unchanged; criticality edits propose a replacement
  draft and retirement together, preserving the original in revision history.
* Every proposal bumps the subject's ``row_version`` so a publisher holding a
  stale ETag cannot publish a package they have not seen.

Lock order is always subject term, then relationship, then relationship type.
"""

from collections import defaultdict
from typing import Literal

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import app.business_terms.repository as term_repository
import app.business_terms.service as term_service
import app.glossaries.repository as glossary_repository
import app.glossaries.service as glossary_service
from app.audit.service import set_audit_actor
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contributions import require_resource_contribution
from app.authorization.principal import Principal
from app.business_terms.models.term import BusinessTerm
from app.core.database.row_version import check_row_version
from app.relationships import repository
from app.relationships.models.relationship import BusinessTermRelationship
from app.relationships.models.relationship_type import RelationshipType
from app.relationships.policy import can_create_relationship_between
from app.relationships.schemas import (
    RelationshipCreate,
    RelationshipPageResponse,
    RelationshipResponse,
    RelationshipUpdate,
)
from app.users.model import User


def etag_for(relationship: BusinessTermRelationship) -> str:
    return f'"{relationship.row_version}"'


def _present(row: repository.RelationshipRow, term_id: int) -> RelationshipResponse:
    direction = "outgoing" if row[0].subject_term_id == term_id else "incoming"
    return _present_as(row, direction)


def _present_as(
    row: repository.RelationshipRow, direction: Literal["outgoing", "incoming"]
) -> RelationshipResponse:
    relationship, subject, target, relationship_type = row
    return RelationshipResponse(
        id=relationship.id,
        direction=direction,
        subject_term_id=subject.id,
        subject_name=subject.name,
        subject_kind=subject.kind,
        subject_glossary_id=subject.glossary_id,
        relationship_type_id=relationship_type.id,
        type_key=relationship_type.key,
        type_label=relationship_type.label,
        type_inverse_label=relationship_type.inverse_label,
        object_term_id=target.id,
        object_name=target.name,
        object_kind=target.kind,
        object_glossary_id=target.glossary_id,
        owning_glossary_id=relationship.owning_glossary_id,
        is_critical=relationship.is_critical,
        replaces_relationship_id=relationship.replaces_relationship_id,
        state=relationship.state,
        pending_retirement=relationship.pending_retirement,
        introduced_revision_id=relationship.introduced_revision_id,
        retired_revision_id=relationship.retired_revision_id,
        created_by_id=relationship.created_by_id,
        updated_by_id=relationship.updated_by_id,
        creator_application_id=relationship.creator_application_id,
        updater_application_id=relationship.updater_application_id,
        row_version=relationship.row_version,
        created_at=relationship.created_at,
        updated_at=relationship.updated_at,
    )


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="This relationship already exists or conflicts with another change",
        ) from None


def _present_one(db: Session, relationship_id: int, term_id: int, actor: User):
    row = repository.get_visible(db, relationship_id, actor)
    if row is None:
        raise HTTPException(status_code=404, detail="Relationship not found")
    return _present(row, term_id)


# --- reads -----------------------------------------------------------------


def list_relationships(
    db: Session,
    term_id: int,
    direction: str,
    actor: Principal,
    include_retired: bool,
    offset: int,
    limit: int,
) -> list[RelationshipResponse]:
    term_service.readable_term(db, term_id, actor)
    rows = repository.list_for_term(
        db, term_id, direction, actor, include_retired, offset, limit
    )
    return [_present(row, term_id) for row in rows]


def list_glossary_relationships(
    db: Session,
    glossary_id: int,
    actor: User,
    *,
    direction: str,
    state: str | None,
    type_id: int | None,
    subject_query: str | None,
    object_query: str | None,
    offset: int,
    limit: int,
) -> RelationshipPageResponse:
    glossary_service.get_readable_glossary(db, glossary_id, actor)
    rows, total = repository.list_for_glossary(
        db,
        glossary_id,
        direction,
        actor,
        state=state,
        type_id=type_id,
        subject_query=subject_query,
        object_query=object_query,
        offset=offset,
        limit=limit,
    )
    items = [
        _present_as(
            row, "outgoing" if row[0].owning_glossary_id == glossary_id else "incoming"
        )
        for row in rows
    ]
    return RelationshipPageResponse(
        items=items, total=total, offset=offset, limit=limit
    )


def get_relationship(
    db: Session, term_id: int, relationship_id: int, actor: User
) -> RelationshipResponse:
    term_service.readable_term(db, term_id, actor)
    row = repository.get_visible(db, relationship_id, actor)
    if row is None or term_id not in (row[0].subject_term_id, row[0].object_term_id):
        raise HTTPException(status_code=404, detail="Relationship not found")
    return _present(row, term_id)


def revision_relationships(
    db: Session, term_id: int, revision_id: int, actor: User
) -> list[RelationshipResponse]:
    """Relationship delta of one exact revision (the review package)."""
    term = term_service.readable_term(db, term_id, actor)
    revision = term_repository.get_revision(db, term_id, revision_id)
    manager = term_service.can_manage(db, term, actor)
    if revision is None or (revision.published_at is None and not manager):
        raise HTTPException(status_code=404, detail="Revision not found")
    if revision.published_at is None and revision.id != term.working_revision_id:
        return []
    rows = repository.list_for_revision(
        db, term_id, revision_id, revision.published_at is None, actor
    )
    return [_present(row, term_id) for row in rows]


# --- writes ----------------------------------------------------------------


def _open_subject(
    db: Session,
    term_id: int,
    actor: User,
    type_id: int | None = None,
    *,
    commit: bool = True,
) -> BusinessTerm:
    # End any snapshot opened while authenticating so reads after the lock see
    # everything committed before the lock was granted.
    if commit:
        db.commit()
    if type_id is not None:
        # Lock order is type, then term. Taking the hierarchy lock after the term
        # lock can deadlock with a writer that holds the object term.
        peek = repository.get_type(db, type_id)
        constrained = peek is not None and (peek.hierarchical or peek.acyclic)
        # The plain read opened a snapshot; end it so later reads follow the locks.
        if commit:
            db.commit()
        if constrained:
            repository.get_type(db, type_id, lock=True)
    subject = term_service.load_for_update(db, term_id, actor)
    term_service.require_manage(db, subject, actor)
    require_resource_contribution(db, actor, subject, CA.RELATIONSHIPS)
    return subject


def _owned_relationship(
    db: Session, subject: BusinessTerm, relationship_id: int
) -> BusinessTermRelationship:
    relationship = repository.get_relationship(db, relationship_id, lock=True)
    if relationship is None or relationship.subject_term_id != subject.id:
        raise HTTPException(status_code=404, detail="Relationship not found")
    if relationship.owning_glossary_id != subject.glossary_id:
        raise HTTPException(
            status_code=409,
            detail="Relationship is not owned by the subject's glossary",
        )
    return relationship


def _reaches(edges: list[tuple[int, int, int]], start: int, goal: int) -> bool:
    adjacency: dict[int, list[int]] = defaultdict(list)
    for _, source, target in edges:
        adjacency[source].append(target)
    seen = {start}
    stack = [start]
    while stack:
        node = stack.pop()
        if node == goal:
            return True
        for neighbour in adjacency[node]:
            if neighbour not in seen:
                seen.add(neighbour)
                stack.append(neighbour)
    return False


def _validate_assertion(
    db: Session,
    subject: BusinessTerm,
    type_id: int,
    object_id: int,
    actor: User,
    exclude_id: int | None = None,
    allow_existing_target: bool = False,
    replaces_id: int | None = None,
) -> RelationshipType:
    relationship_type = repository.get_type(db, type_id)
    if (
        relationship_type is None
        or relationship_type.glossary_id != subject.glossary_id
    ):
        raise HTTPException(
            status_code=422,
            detail="Relationship type is not available in the subject's glossary",
        )
    if relationship_type.hierarchical or relationship_type.acyclic:
        # Serialises hierarchy writers so concurrent inserts cannot form a cycle.
        relationship_type = repository.get_type(db, type_id, lock=True)
        assert relationship_type is not None
    if relationship_type.state != "active":
        raise HTTPException(status_code=409, detail="Relationship type is retired")

    try:
        target = term_service.readable_term(db, object_id, actor)
    except HTTPException as error:
        if error.status_code != 404:
            raise
        raise HTTPException(
            422, "Object must be an existing readable business term"
        ) from None
    target_glossary = (
        glossary_repository.get_glossary(db, target.glossary_id) if target else None
    )
    # Unreadable and missing targets are indistinguishable to the caller.
    if (
        target is None
        or target_glossary is None
        or not glossary_service.can_read(db, target_glossary, actor)
    ):
        raise HTTPException(
            status_code=422, detail="Object must be an existing readable business term"
        )
    subject_glossary = glossary_repository.get_glossary(db, subject.glossary_id)
    if subject_glossary is None or (
        not allow_existing_target
        and not can_create_relationship_between(subject_glossary, target_glossary)
    ):
        raise HTTPException(
            status_code=422,
            detail="Cross-glossary relationships are not enabled for these glossaries.",
        )
    if target.archived:
        raise HTTPException(status_code=409, detail="Object business term is archived")
    if target.id == subject.id and not relationship_type.allow_self:
        raise HTTPException(
            status_code=422, detail="This relationship type does not allow self links"
        )
    existing = repository.find_active(db, subject.id, type_id, object_id)
    if existing is not None and existing.id not in (exclude_id, replaces_id):
        raise HTTPException(status_code=409, detail="This relationship already exists")
    if relationship_type.hierarchical or relationship_type.acyclic:
        edges = [
            edge for edge in repository.live_edges(db, type_id) if edge[0] != exclude_id
        ]
        if _reaches(edges, object_id, subject.id):
            raise HTTPException(
                status_code=422,
                detail="This relationship would create a cycle in a hierarchy type",
            )
    return relationship_type


def _propose(db: Session, subject: BusinessTerm, actor: User, reason: str) -> None:
    term_service.ensure_working_revision(db, subject, actor, reason)


def create_relationship(
    db: Session,
    term_id: int,
    data: RelationshipCreate,
    actor: User,
    *,
    commit: bool = True,
) -> RelationshipResponse:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    subject = _open_subject(
        db, term_id, actor, data.relationship_type_id, commit=commit
    )
    term_service.require_active(subject)
    _validate_assertion(
        db, subject, data.relationship_type_id, data.object_term_id, actor
    )
    _propose(db, subject, actor, "Relationship change")
    relationship = BusinessTermRelationship(
        subject_term_id=subject.id,
        relationship_type_id=data.relationship_type_id,
        object_term_id=data.object_term_id,
        owning_glossary_id=subject.glossary_id,
        is_critical=data.is_critical,
        state="draft",
        created_by_id=actor.id,
        updated_by_id=actor.id,
    )
    db.add(relationship)
    db.flush()
    if commit:
        _commit(db)
    return _present_one(db, relationship.id, term_id, actor)


def update_relationship(
    db: Session,
    term_id: int,
    relationship_id: int,
    data: RelationshipUpdate,
    actor: User,
    expected_version: int | None,
) -> RelationshipResponse:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    subject = _open_subject(db, term_id, actor, data.relationship_type_id)
    term_service.require_active(subject)
    relationship = _owned_relationship(db, subject, relationship_id)
    check_row_version(relationship.row_version, expected_version, "relationship")
    criticality = (
        data.is_critical
        if "is_critical" in data.model_fields_set
        else relationship.is_critical
    )
    if relationship.state == "published":
        # A criticality edit is the existing retire/recreate workflow, proposed atomically.
        if (
            data.relationship_type_id != relationship.relationship_type_id
            or data.object_term_id != relationship.object_term_id
        ):
            raise HTTPException(
                409, "Published endpoints cannot be edited; retire and recreate"
            )
        if relationship.pending_retirement:
            raise HTTPException(409, "A change to this relationship is already pending")
        _validate_assertion(
            db,
            subject,
            data.relationship_type_id,
            data.object_term_id,
            actor,
            exclude_id=relationship.id,
            allow_existing_target=True,
        )
        if criticality == relationship.is_critical:
            raise HTTPException(
                409,
                "Published relationships require a criticality change; otherwise retire and recreate",
            )
        _propose(db, subject, actor, "Relationship criticality change")
        relationship.pending_retirement = True
        relationship.updated_by_id = actor.id
        relationship.updater_application_id = None
        relationship.row_version += 1
        db.flush()
        replacement = BusinessTermRelationship(
            subject_term_id=subject.id,
            relationship_type_id=relationship.relationship_type_id,
            object_term_id=relationship.object_term_id,
            owning_glossary_id=subject.glossary_id,
            is_critical=criticality,
            replaces_relationship_id=relationship.id,
            state="draft",
            created_by_id=actor.id,
            updated_by_id=actor.id,
        )
        db.add(replacement)
        db.flush()
        _commit(db)
        return _present_one(db, replacement.id, term_id, actor)
    if relationship.state != "draft":
        raise HTTPException(
            status_code=409,
            detail="Published relationships cannot be edited; retire and recreate",
        )
    if relationship.replaces_relationship_id is not None and (
        data.relationship_type_id != relationship.relationship_type_id
        or data.object_term_id != relationship.object_term_id
    ):
        raise HTTPException(409, "A replacement draft can only change criticality")
    _validate_assertion(
        db,
        subject,
        data.relationship_type_id,
        data.object_term_id,
        actor,
        exclude_id=relationship.id,
        allow_existing_target=data.object_term_id == relationship.object_term_id,
        replaces_id=relationship.replaces_relationship_id,
    )
    _propose(db, subject, actor, "Relationship change")
    relationship.relationship_type_id = data.relationship_type_id
    relationship.object_term_id = data.object_term_id
    relationship.is_critical = criticality
    relationship.updated_by_id = actor.id
    relationship.updater_application_id = None
    relationship.row_version += 1
    _commit(db)
    return _present_one(db, relationship.id, term_id, actor)


def delete_draft(
    db: Session,
    term_id: int,
    relationship_id: int,
    actor: User,
    expected_version: int | None,
) -> None:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    subject = _open_subject(db, term_id, actor)
    term_service.require_active(subject)
    relationship = _owned_relationship(db, subject, relationship_id)
    check_row_version(relationship.row_version, expected_version, "relationship")
    if relationship.state != "draft":
        raise HTTPException(
            status_code=409,
            detail="Only unpublished relationships can be deleted; request retirement",
        )
    _propose(db, subject, actor, "Relationship change")
    original_id = relationship.replaces_relationship_id
    db.delete(relationship)
    if original_id is not None:
        # Remove the reserved draft before restoring the original's active uniqueness marker.
        db.flush()
        original = _owned_relationship(db, subject, original_id)
        original.pending_retirement = False
        original.updated_by_id = actor.id
        original.updater_application_id = None
        original.row_version += 1
    _commit(db)


def set_pending_retirement(
    db: Session,
    term_id: int,
    relationship_id: int,
    retire: bool,
    actor: User,
    expected_version: int | None,
) -> RelationshipResponse:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    subject = _open_subject(db, term_id, actor)
    term_service.require_active(subject)
    relationship = _owned_relationship(db, subject, relationship_id)
    check_row_version(relationship.row_version, expected_version, "relationship")
    if relationship.state != "published":
        raise HTTPException(
            status_code=409,
            detail="Only published relationships can be retired; delete drafts instead",
        )
    if relationship.pending_retirement == retire:
        raise HTTPException(
            status_code=409,
            detail="Retirement is already requested"
            if retire
            else "No retirement is pending",
        )
    _propose(db, subject, actor, "Relationship change")
    if not retire:
        replacement = repository.replacement_for(db, relationship.id)
        if replacement is not None:
            db.delete(replacement)
            db.flush()
    relationship.pending_retirement = retire
    relationship.updated_by_id = actor.id
    relationship.updater_application_id = None
    relationship.row_version += 1
    _commit(db)
    return _present_one(db, relationship.id, term_id, actor)
