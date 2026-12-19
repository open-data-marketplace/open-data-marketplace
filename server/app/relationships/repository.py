"""Persistence for relationship types and typed term relationships."""

from sqlalchemy import ColumnElement, Select, and_, func, or_, select, true
from sqlalchemy.orm import Session, aliased

from app.authorization import domain_scope, policy
from app.authorization.principal import ApplicationPrincipal, Principal
from app.business_terms.models.term import BusinessTerm
from app.core.database.expressions import escape_like_literal
from app.glossaries.model import Glossary
from app.glossaries.repository import reference_visibility_clause, visibility_clause
from app.relationships.models.relationship import BusinessTermRelationship
from app.relationships.models.relationship_type import RelationshipType

Subject = aliased(BusinessTerm, name="subject_term")
Object = aliased(BusinessTerm, name="object_term")
SubjectGlossary = aliased(Glossary, name="subject_glossary")
ObjectGlossary = aliased(Glossary, name="object_glossary")

RelationshipRow = tuple[
    BusinessTermRelationship, BusinessTerm, BusinessTerm, RelationshipType
]


def get_type(
    db: Session, type_id: int, *, lock: bool = False
) -> RelationshipType | None:
    statement = select(RelationshipType).where(RelationshipType.id == type_id)
    if lock:
        statement = statement.with_for_update().execution_options(
            populate_existing=True
        )
    return db.scalar(statement)


def get_type_in_glossary(
    db: Session, glossary_id: int, type_id: int, *, lock: bool = False
) -> RelationshipType | None:
    statement = select(RelationshipType).where(
        RelationshipType.glossary_id == glossary_id, RelationshipType.id == type_id
    )
    if lock:
        statement = statement.with_for_update().execution_options(
            populate_existing=True
        )
    return db.scalar(statement)


def list_types(
    db: Session, glossary_id: int, include_retired: bool, *, lock: bool = False
) -> list[RelationshipType]:
    statement = select(RelationshipType).where(
        RelationshipType.glossary_id == glossary_id
    )
    if not include_retired:
        statement = statement.where(RelationshipType.state == "active")
    if lock:
        statement = statement.with_for_update().execution_options(
            populate_existing=True
        )
    return list(db.scalars(statement.order_by(RelationshipType.key)))


def get_type_by_key(db: Session, glossary_id: int, key: str) -> RelationshipType | None:
    return db.scalar(
        select(RelationshipType)
        .where(RelationshipType.glossary_id == glossary_id, RelationshipType.key == key)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def count_types(db: Session, glossary_id: int) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(RelationshipType)
            .where(RelationshipType.glossary_id == glossary_id)
        )
        or 0
    )


def count_assertions_of_type(db: Session, type_id: int) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(BusinessTermRelationship)
            .where(BusinessTermRelationship.relationship_type_id == type_id)
        )
        or 0
    )


def get_relationship(
    db: Session, relationship_id: int, *, lock: bool = False
) -> BusinessTermRelationship | None:
    statement = select(BusinessTermRelationship).where(
        BusinessTermRelationship.id == relationship_id
    )
    if lock:
        statement = statement.with_for_update().execution_options(
            populate_existing=True
        )
    return db.scalar(statement)


def find_active(
    db: Session, subject_id: int, type_id: int, object_id: int
) -> BusinessTermRelationship | None:
    return db.scalar(
        select(BusinessTermRelationship).where(
            BusinessTermRelationship.subject_term_id == subject_id,
            BusinessTermRelationship.relationship_type_id == type_id,
            BusinessTermRelationship.object_term_id == object_id,
            BusinessTermRelationship.state != "retired",
        )
    )


def replacement_for(
    db: Session, relationship_id: int
) -> BusinessTermRelationship | None:
    # One reviewed replacement may reserve the original's connection at a time.
    return db.scalar(
        select(BusinessTermRelationship).where(
            BusinessTermRelationship.replaces_relationship_id == relationship_id,
            BusinessTermRelationship.state == "draft",
        )
    )


def live_edges(db: Session, type_id: int) -> list[tuple[int, int, int]]:
    """All non-retired (id, subject, object) edges of a type, for cycle checks."""
    # A locking read returns the latest committed edges even when this
    # transaction's consistent-read snapshot is older than a concurrent writer.
    return [
        (row[0], row[1], row[2])
        for row in db.execute(
            select(
                BusinessTermRelationship.id,
                BusinessTermRelationship.subject_term_id,
                BusinessTermRelationship.object_term_id,
            )
            .where(
                BusinessTermRelationship.relationship_type_id == type_id,
                BusinessTermRelationship.state != "retired",
            )
            .with_for_update()
        )
    ]


def subject_relationships(
    db: Session, subject_id: int, states: tuple[str, ...]
) -> list[BusinessTermRelationship]:
    return list(
        db.scalars(
            select(BusinessTermRelationship)
            .where(
                BusinessTermRelationship.subject_term_id == subject_id,
                BusinessTermRelationship.state.in_(states),
            )
            .order_by(BusinessTermRelationship.id)
        )
    )


def _base_select() -> Select:
    return (
        select(BusinessTermRelationship, Subject, Object, RelationshipType)
        .join(Subject, Subject.id == BusinessTermRelationship.subject_term_id)
        .join(Object, Object.id == BusinessTermRelationship.object_term_id)
        .join(
            RelationshipType,
            RelationshipType.id == BusinessTermRelationship.relationship_type_id,
        )
        .join(SubjectGlossary, SubjectGlossary.id == Subject.glossary_id)
        .join(ObjectGlossary, ObjectGlossary.id == Object.glossary_id)
    )


def _readable(
    glossary: type[Glossary], user: Principal | ApplicationPrincipal | None
) -> ColumnElement[bool]:
    # Both ends must be readable; a public neighbour must never reveal a private term.
    if user is None:
        return glossary.status == "public"
    clause = visibility_clause(user, glossary)
    return true() if clause is None else clause


def _visible(user: Principal, include_retired: bool) -> ColumnElement[bool]:
    """Apply lifecycle rules and independent-agent scope before serialisation.

    Readers see published assertions between readable, non-archived terms.
    The subject's managers also see its drafts and, on request, retired history.
    """
    manager = policy.is_admin(user) or domain_scope.responsibility_in_domain(
        user, SubjectGlossary.domain_id.expression
    )
    manager_states = (
        ("draft", "published", "retired")
        if include_retired
        else (
            "draft",
            "published",
        )
    )
    return and_(
        _readable(SubjectGlossary, user),
        _readable(ObjectGlossary, user),
        reference_visibility_clause(user, Subject),
        reference_visibility_clause(user, Object),
        or_(
            and_(
                BusinessTermRelationship.state == "published",
                Subject.archived.is_(False),
                Object.archived.is_(False),
            ),
            and_(manager, BusinessTermRelationship.state.in_(manager_states)),
        ),
    )


def published_visible(
    user: Principal | ApplicationPrincipal | None,
) -> ColumnElement[bool]:
    """Published assertions between readable, published, non-archived terms.

    Drafts are excluded for every caller, managers included, so graph reads only
    ever expose published meaning.
    """
    return and_(
        _readable(SubjectGlossary, user),
        _readable(ObjectGlossary, user),
        BusinessTermRelationship.state == "published",
        Subject.archived.is_(False),
        Object.archived.is_(False),
        reference_visibility_clause(user, Subject),
        reference_visibility_clause(user, Object),
        Subject.effective_published_revision_id.is_not(None),
        Object.effective_published_revision_id.is_not(None),
    )


def list_for_term(
    db: Session,
    term_id: int,
    direction: str,
    user: Principal,
    include_retired: bool,
    offset: int,
    limit: int,
) -> list[RelationshipRow]:
    endpoints: list[ColumnElement[bool]] = []
    if direction in ("outgoing", "both"):
        endpoints.append(BusinessTermRelationship.subject_term_id == term_id)
    if direction in ("incoming", "both"):
        endpoints.append(BusinessTermRelationship.object_term_id == term_id)
    statement = (
        _base_select()
        .where(or_(*endpoints), _visible(user, include_retired))
        .order_by(BusinessTermRelationship.id)
        .offset(offset)
        .limit(limit)
    )
    return [tuple(row) for row in db.execute(statement)]  # type: ignore[misc]


def list_for_glossary(
    db: Session,
    glossary_id: int,
    direction: str,
    user: Principal,
    *,
    state: str | None,
    type_id: int | None,
    subject_query: str | None,
    object_query: str | None,
    offset: int,
    limit: int,
) -> tuple[list[RelationshipRow], int]:
    """Assertions owned by (outgoing) or pointing into (incoming) one glossary."""
    outgoing = BusinessTermRelationship.owning_glossary_id == glossary_id
    incoming = and_(
        ObjectGlossary.id == glossary_id,
        BusinessTermRelationship.owning_glossary_id != glossary_id,
    )
    scope = {"outgoing": outgoing, "incoming": incoming}.get(
        direction, or_(outgoing, incoming)
    )
    conditions: list[ColumnElement[bool]] = [
        scope,
        _visible(user, state in (None, "retired")),
    ]
    if state is not None:
        conditions.append(BusinessTermRelationship.state == state)
    if type_id is not None:
        conditions.append(BusinessTermRelationship.relationship_type_id == type_id)
    for column, text in ((Subject.name, subject_query), (Object.name, object_query)):
        if text:
            escaped = escape_like_literal(text)
            conditions.append(column.ilike(f"%{escaped}%", escape="\\"))
    total = (
        db.scalar(
            select(func.count())
            .select_from(BusinessTermRelationship)
            .join(Subject, Subject.id == BusinessTermRelationship.subject_term_id)
            .join(Object, Object.id == BusinessTermRelationship.object_term_id)
            .join(SubjectGlossary, SubjectGlossary.id == Subject.glossary_id)
            .join(ObjectGlossary, ObjectGlossary.id == Object.glossary_id)
            .where(*conditions)
        )
        or 0
    )
    statement = (
        _base_select()
        .where(*conditions)
        .order_by(Subject.name, BusinessTermRelationship.id)
        .offset(offset)
        .limit(limit)
    )
    return [tuple(row) for row in db.execute(statement)], total  # type: ignore[misc]


def get_visible(
    db: Session, relationship_id: int, user: Principal, include_retired: bool = True
) -> RelationshipRow | None:
    statement = _base_select().where(
        BusinessTermRelationship.id == relationship_id,
        _visible(user, include_retired),
    )
    row = db.execute(statement).first()
    return tuple(row) if row else None  # type: ignore[return-value]


def list_for_revision(
    db: Session, term_id: int, revision_id: int, working: bool, user: Principal
) -> list[RelationshipRow]:
    if working:
        changed = and_(
            BusinessTermRelationship.subject_term_id == term_id,
            or_(
                BusinessTermRelationship.state == "draft",
                and_(
                    BusinessTermRelationship.state == "published",
                    BusinessTermRelationship.pending_retirement.is_(True),
                ),
            ),
        )
    else:
        changed = and_(
            BusinessTermRelationship.subject_term_id == term_id,
            or_(
                BusinessTermRelationship.introduced_revision_id == revision_id,
                BusinessTermRelationship.retired_revision_id == revision_id,
            ),
        )
    statement = (
        _base_select()
        .where(changed, _visible(user, True))
        .order_by(BusinessTermRelationship.id)
    )
    return [tuple(row) for row in db.execute(statement)]  # type: ignore[misc]


def outgoing_history(
    db: Session, term_id: int, user: Principal
) -> list[RelationshipRow]:
    # The subject owns the review history, and both endpoints keep their ordinary visibility rules.
    statement = (
        _base_select()
        .where(
            BusinessTermRelationship.subject_term_id == term_id,
            _visible(user, include_retired=True),
        )
        .order_by(BusinessTermRelationship.id)
    )
    return [tuple(row) for row in db.execute(statement)]  # type: ignore[misc]
