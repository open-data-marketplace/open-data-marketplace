"""Batched, indexed reads for glossary models and term neighborhoods.

Every query applies the published and readability filters in SQL, so counts and
traversal never see an unreadable, archived, unpublished or draft row.
"""

from collections.abc import Collection
from dataclasses import dataclass

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.orm import Session

from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import BusinessTermKind
from app.glossaries.model import Glossary
from app.glossaries.repository import reference_visibility_clause
from app.relationships.models.relationship import BusinessTermRelationship
from app.relationships.models.relationship_type import RelationshipType
from app.relationships.repository import (
    Object,
    ObjectGlossary,
    Subject,
    SubjectGlossary,
    _readable,
    published_visible,
)
from app.users.model import User


@dataclass(frozen=True)
class EdgeRow:
    id: int
    subject_id: int
    object_id: int
    type_id: int
    type_key: str
    type_label: str
    type_inverse_label: str | None
    owning_glossary_id: int
    is_critical: bool


@dataclass(frozen=True)
class NodeRow:
    id: int
    name: str
    kind: BusinessTermKind
    definition: str
    glossary_id: int
    glossary_name: str
    published_revision_id: int


def _joined(statement):
    return (
        statement.join(Subject, Subject.id == BusinessTermRelationship.subject_term_id)
        .join(Object, Object.id == BusinessTermRelationship.object_term_id)
        .join(SubjectGlossary, SubjectGlossary.id == Subject.glossary_id)
        .join(ObjectGlossary, ObjectGlossary.id == Object.glossary_id)
    )


def _conditions(
    user: User | None, type_ids: Collection[int]
) -> list[ColumnElement[bool]]:
    conditions = [published_visible(user)]
    if type_ids:
        conditions.append(
            BusinessTermRelationship.relationship_type_id.in_(list(type_ids))
        )
    return conditions


def _touching(nodes: Collection[int], direction: str) -> ColumnElement[bool]:
    endpoints: list[ColumnElement[bool]] = []
    if direction in ("outgoing", "both"):
        endpoints.append(BusinessTermRelationship.subject_term_id.in_(list(nodes)))
    if direction in ("incoming", "both"):
        endpoints.append(BusinessTermRelationship.object_term_id.in_(list(nodes)))
    return or_(*endpoints)


def visible_edges(
    db: Session,
    frontier: Collection[int],
    direction: str,
    type_ids: Collection[int],
    user: User | None,
    limit: int | None = None,
) -> list[EdgeRow]:
    """Visible assertions leaving or entering the frontier, ordered by id."""
    statement = _joined(
        select(
            BusinessTermRelationship.id,
            BusinessTermRelationship.subject_term_id,
            BusinessTermRelationship.object_term_id,
            RelationshipType.id,
            RelationshipType.key,
            RelationshipType.label,
            RelationshipType.inverse_label,
            BusinessTermRelationship.owning_glossary_id,
            BusinessTermRelationship.is_critical,
        ).select_from(BusinessTermRelationship)
    ).join(
        RelationshipType,
        RelationshipType.id == BusinessTermRelationship.relationship_type_id,
    )
    statement = (
        statement.where(_touching(frontier, direction), *_conditions(user, type_ids))
        .order_by(BusinessTermRelationship.id)
        .limit(limit)
    )
    return [EdgeRow(*row) for row in db.execute(statement)]


def glossary_edges_statement(glossary_id: int, user: User | None):
    """Only incident assertions; never expand from an external endpoint."""
    return (
        _joined(
            select(
                BusinessTermRelationship.id,
                BusinessTermRelationship.subject_term_id,
                BusinessTermRelationship.object_term_id,
                RelationshipType.id,
                RelationshipType.key,
                RelationshipType.label,
                RelationshipType.inverse_label,
                BusinessTermRelationship.owning_glossary_id,
                BusinessTermRelationship.is_critical,
            ).select_from(BusinessTermRelationship)
        )
        .join(
            RelationshipType,
            RelationshipType.id == BusinessTermRelationship.relationship_type_id,
        )
        .where(
            or_(Subject.glossary_id == glossary_id, Object.glossary_id == glossary_id),
            published_visible(user),
        )
    )


def _published_nodes_statement(user: User | None):
    # Graph nodes expose only readable, published meaning, including the authority behind references.
    return (
        select(BusinessTerm.id, BusinessTerm.glossary_id)
        .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
        .where(
            BusinessTerm.archived.is_(False),
            BusinessTerm.effective_published_revision_id.is_not(None),
            reference_visibility_clause(user),
            _readable(Glossary, user),
        )
    )


def glossary_node_ids_statement(glossary_id: int, user: User | None):
    # Standalone published Terms belong to their Glossary graph even without assertions.
    return (
        _published_nodes_statement(user)
        .with_only_columns(BusinessTerm.id)
        .where(BusinessTerm.glossary_id == glossary_id)
    )


def glossary_node_page(
    db: Session, glossary_id: int, user: User | None, after_id: int, limit: int
) -> list[int]:
    return list(
        db.scalars(
            glossary_node_ids_statement(glossary_id, user)
            .where(BusinessTerm.id > after_id)
            .order_by(BusinessTerm.id)
            .limit(limit)
        )
    )


def glossary_edge_page(
    db: Session, glossary_id: int, user: User | None, after_id: int, limit: int
) -> list[EdgeRow]:
    statement = (
        glossary_edges_statement(glossary_id, user)
        .where(BusinessTermRelationship.id > after_id)
        .order_by(BusinessTermRelationship.id)
        .limit(limit)
    )
    return [EdgeRow(*row) for row in db.execute(statement)]


def glossary_counts(
    db: Session, glossary_id: int, user: User | None
) -> tuple[int, int]:
    # Bound the candidates to this Glossary and its immediate relationship endpoints before checking visibility.
    local_ids = select(BusinessTerm.id).where(BusinessTerm.glossary_id == glossary_id)
    candidates = (
        select(
            BusinessTermRelationship.subject_term_id,
            BusinessTermRelationship.object_term_id,
        )
        .where(
            BusinessTermRelationship.state == "published",
            or_(
                BusinessTermRelationship.subject_term_id.in_(local_ids),
                BusinessTermRelationship.object_term_id.in_(local_ids),
            ),
        )
        .cte("candidate_edges")
        .prefix_with("MATERIALIZED")
    )
    candidate_ids = local_ids.union(
        select(candidates.c.subject_term_id), select(candidates.c.object_term_id)
    ).subquery()
    # Evaluate each candidate Term's publication and access rules once, rather than once per relationship join.
    visible = (
        _published_nodes_statement(user)
        .where(BusinessTerm.id.in_(select(candidate_ids.c.id)))
        .cte("visible_nodes")
        .prefix_with("MATERIALIZED")
    )
    visible_ids = select(visible.c.id)
    incident = (
        select(candidates.c.subject_term_id, candidates.c.object_term_id)
        .where(
            candidates.c.subject_term_id.in_(visible_ids),
            candidates.c.object_term_id.in_(visible_ids),
        )
        .cte("incident_edges")
        .prefix_with("MATERIALIZED")
    )
    # Include standalone Terms, and include external context only through a fully readable assertion.
    endpoints = (
        select(visible.c.id)
        .where(visible.c.glossary_id == glossary_id)
        .union(select(incident.c.subject_term_id), select(incident.c.object_term_id))
        .subquery()
    )
    # One statement keeps node and edge totals on the same database snapshot.
    counts = db.execute(
        select(
            select(func.count()).select_from(endpoints).scalar_subquery(),
            select(func.count()).select_from(incident).scalar_subquery(),
        )
    ).one()
    return counts[0], counts[1]


def load_nodes(
    db: Session, ids: Collection[int], user: User | None
) -> dict[int, NodeRow]:
    """Read names, kinds and definitions from the effective published revision."""
    statement = (
        select(
            BusinessTerm.id,
            BusinessTermRevision.name,
            BusinessTermRevision.kind,
            BusinessTermRevision.definition,
            BusinessTerm.glossary_id,
            Glossary.name,
            BusinessTerm.effective_published_revision_id,
        )
        .select_from(BusinessTerm)
        .join(
            BusinessTermRevision,
            and_(
                BusinessTermRevision.id == BusinessTerm.effective_published_revision_id,
                BusinessTermRevision.business_term_id
                == func.coalesce(
                    BusinessTerm.referenced_business_concept_id, BusinessTerm.id
                ),
            ),
        )
        .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
        .where(
            BusinessTerm.id.in_(list(ids)),
            BusinessTerm.archived.is_(False),
            reference_visibility_clause(user),
            _readable(Glossary, user),
        )
    )
    return {row[0]: NodeRow(*row) for row in db.execute(statement)}


def count_incident(
    db: Session,
    nodes: Collection[int],
    direction: str,
    type_ids: Collection[int],
    user: User | None,
) -> dict[int, int]:
    """Visible incident assertions per node; a self-link counts once."""
    totals: dict[int, int] = {}
    outgoing = direction in ("outgoing", "both")
    incoming = direction in ("incoming", "both")
    if outgoing:
        column = BusinessTermRelationship.subject_term_id
        statement = _joined(
            select(column, func.count()).select_from(BusinessTermRelationship)
        ).where(column.in_(list(nodes)), *_conditions(user, type_ids))
        for node_id, count in db.execute(statement.group_by(column)):
            totals[node_id] = totals.get(node_id, 0) + count
    if incoming:
        column = BusinessTermRelationship.object_term_id
        conditions = [column.in_(list(nodes)), *_conditions(user, type_ids)]
        if outgoing:
            conditions.append(BusinessTermRelationship.subject_term_id != column)
        statement = _joined(
            select(column, func.count()).select_from(BusinessTermRelationship)
        ).where(*conditions)
        for node_id, count in db.execute(statement.group_by(column)):
            totals[node_id] = totals.get(node_id, 0) + count
    return totals
