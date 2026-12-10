"""Persistence queries for the glossary hierarchy and glossary terms."""

from typing import Literal, overload

from sqlalchemy import ColumnElement, Select, and_, func, inspect, or_, select
from sqlalchemy.orm import Session, aliased, with_loader_criteria

from app.authorization import domain_scope, policy
from app.authorization.principal import AgentPrincipal, ApplicationPrincipal, Principal
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import BusinessTermKind
from app.core.database.expressions import escape_like_literal
from app.glossaries.model import Glossary
from app.tags.entity_types import TagEntityType
from app.tags.filtering import TagFilter, tag_predicate
from app.users.model import User


def public_visibility_clause(
    glossary: type[Glossary] = Glossary,
) -> ColumnElement[bool]:
    # Anonymous publication and authenticated reads share the explicit public flag.
    return glossary.status == "public"


@overload
def visibility_clause(
    user: AgentPrincipal | ApplicationPrincipal, glossary: type[Glossary] = Glossary
) -> ColumnElement[bool]:
    # Machine identities always receive a public, exact-domain visibility restriction.
    ...


@overload
def visibility_clause(
    user: Principal | ApplicationPrincipal, glossary: type[Glossary] = Glossary
) -> ColumnElement[bool] | None:
    # Human administrators may read without a Glossary visibility restriction.
    ...


def visibility_clause(
    user: Principal | ApplicationPrincipal, glossary: type[Glossary] = Glossary
) -> ColumnElement[bool] | None:
    """Keep private catalogue metadata within its glossary and exact-domain governance team."""
    if isinstance(user, (AgentPrincipal, ApplicationPrincipal)):
        # Independent agents and applications remain limited to public glossaries in their assigned domain.
        return (glossary.domain_id == user.domain_id) & public_visibility_clause(
            glossary
        )
    if policy.is_admin(user):
        return None
    return (
        public_visibility_clause(glossary)
        | (glossary.glossary_owner_id == user.id)
        | domain_scope.responsibility_in_domain(user, glossary.domain_id.expression)
    )


def reference_visibility_clause(
    user: Principal | ApplicationPrincipal | None,
    term: type[BusinessTerm] = BusinessTerm,
) -> ColumnElement[bool]:
    # Importing into a public Collection never republishes a private authoritative definition.
    authoritative = BusinessTerm.__table__.alias("reference_visibility_source")
    source_glossary = aliased(Glossary)
    readable = (
        public_visibility_clause(source_glossary)
        if user is None
        else visibility_clause(user, source_glossary)
    )
    source = (
        select(authoritative.c.id)
        .join(source_glossary, source_glossary.id == authoritative.c.glossary_id)
        # A Core correlation keeps the ORM's term filter from re-entering its own source query.
        .where(
            authoritative.c.id
            == inspect(term).selectable.c.referenced_business_concept_id
        )
    )
    if readable is not None:
        source = source.where(readable)
    return or_(term.referenced_business_concept_id.is_(None), source.exists())


def reference_read_options(user: Principal | None):
    # Apply source readability to nested parent references as well as the selected concept.
    return with_loader_criteria(
        BusinessTerm, reference_visibility_clause(user), include_aliases=True
    )


def restrict_to_visible(statement: Select, user: Principal) -> Select:
    clause = visibility_clause(user)
    statement = statement if clause is None else statement.where(clause)
    if isinstance(user, User) and user.role == "guest":
        from app.authorization.experience_access import guest_catalogue_available

        statement = statement.where(guest_catalogue_available("glossary"))
    return statement.options(reference_read_options(user))


def get_glossary(
    db: Session, glossary_id: int, *, lock: bool = False
) -> Glossary | None:
    if lock:
        return db.scalar(
            select(Glossary).where(Glossary.id == glossary_id).with_for_update()
        )
    return db.get(Glossary, glossary_id)


def lock_glossary_hierarchy(db: Session) -> dict[int, Glossary]:
    # A stable whole-hierarchy lock prevents concurrent reparenting from creating cycles.
    glossaries = db.scalars(
        select(Glossary)
        .order_by(Glossary.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    return {glossary.id: glossary for glossary in glossaries}


def list_glossaries(
    db: Session,
    user: Principal,
    *,
    domain_id: int | None,
    parent_id: int | None,
    roots_only: bool,
    offset: int,
    limit: int,
    tag_filter: TagFilter | None = None,
    scope: Literal["terms", "collections", "collection_management"] | None = None,
) -> list[Glossary]:
    statement = restrict_to_visible(select(Glossary), user)
    # New Glossaries stay discoverable before their first term; empty Collections stay in management.
    if scope == "collection_management":
        statement = statement.where(Glossary.is_collection.is_(True))
    elif scope in ("terms", "collections"):
        kinds = (
            ("business_term",)
            if scope == "terms"
            else ("business_object", "business_attribute")
        )
        contents = (
            select(BusinessTerm.id)
            .where(
                BusinessTerm.glossary_id == Glossary.id,
                BusinessTerm.current.is_(True),
                BusinessTerm.archived.is_(False),
                BusinessTerm.kind.in_(kinds),
            )
            .exists()
        )
        statement = statement.where(
            or_(Glossary.is_collection.is_(False), contents)
            if scope == "terms"
            else contents
        )
    # Keep private glossary visibility in the same SQL query as Tag filtering.
    if tag_filter and tag_filter.ids:
        statement = statement.where(
            tag_predicate(TagEntityType.GLOSSARY, Glossary.id.expression, tag_filter)
        )
    if domain_id is not None:
        statement = statement.where(Glossary.domain_id == domain_id)
    if parent_id is not None:
        statement = statement.where(Glossary.glossary_parent_id == parent_id)
    elif roots_only:
        statement = statement.where(Glossary.glossary_parent_id.is_(None))
    statement = statement.order_by(Glossary.id).offset(offset).limit(limit)
    return list(db.scalars(statement).all())


def list_children(
    db: Session, user: Principal, parent_id: int, offset: int, limit: int
) -> list[Glossary]:
    statement = restrict_to_visible(
        select(Glossary).where(Glossary.glossary_parent_id == parent_id), user
    )
    statement = (
        statement.order_by(Glossary.name, Glossary.id).offset(offset).limit(limit)
    )
    return list(db.scalars(statement).all())


def relationship_target_glossaries(
    db: Session,
    user: Principal,
    source: Glossary,
    query: str | None,
    offset: int,
    limit: int,
    exclude_ids: set[int],
) -> list[tuple[Glossary, int]]:
    """Search visible glossaries with one aggregate count of available terms."""
    if not source.allow_outgoing_cross_glossary_relationships:
        return []

    statement = (
        select(Glossary, func.count(BusinessTerm.id))
        .outerjoin(
            BusinessTerm,
            and_(
                BusinessTerm.glossary_id == Glossary.id,
                BusinessTerm.archived.is_(False),
                reference_visibility_clause(user),
            ),
        )
        .where(
            Glossary.id != source.id,
            Glossary.allow_incoming_cross_glossary_relationships.is_(True),
        )
    )
    if exclude_ids:
        statement = statement.where(Glossary.id.not_in(exclude_ids))
    clause = visibility_clause(user)
    if clause is not None:
        statement = statement.where(clause)
    if query:
        escaped = escape_like_literal(query)
        pattern = f"%{escaped}%"
        statement = statement.where(
            or_(
                Glossary.name.ilike(pattern, escape="\\"),
                Glossary.description.ilike(pattern, escape="\\"),
            )
        )
    statement = (
        statement.group_by(Glossary.id)
        .order_by(Glossary.name, Glossary.id)
        .offset(offset)
        .limit(limit)
    )
    return list(db.execute(statement))


def eligible_relationship_target_glossary_ids(
    db: Session,
    user: Principal,
    source: Glossary,
    glossary_ids: set[int],
) -> set[int]:
    """Resolve all requested external glossaries in one visible, eligibility-filtered query."""
    if not glossary_ids or not source.allow_outgoing_cross_glossary_relationships:
        return set()
    statement = select(Glossary.id).where(
        Glossary.id.in_(glossary_ids),
        Glossary.id != source.id,
        Glossary.allow_incoming_cross_glossary_relationships.is_(True),
    )
    clause = visibility_clause(user)
    if clause is not None:
        statement = statement.where(clause)
    return set(db.scalars(statement).all())


def count_children(db: Session, glossary_id: int) -> int:
    return (
        db.scalar(
            select(func.count()).where(Glossary.glossary_parent_id == glossary_id)
        )
        or 0
    )


def count_terms(db: Session, glossary_id: int) -> int:
    return (
        db.scalar(select(func.count()).where(BusinessTerm.glossary_id == glossary_id))
        or 0
    )


def list_terms(
    db: Session,
    glossary_id: int,
    *,
    owner_id: int | None,
    status: str | None,
    offset: int,
    limit: int,
    kinds: list[BusinessTermKind] | None = None,
    actor: Principal | None = None,
) -> tuple[list[BusinessTerm], int]:
    filters = [
        BusinessTerm.glossary_id == glossary_id,
        reference_visibility_clause(actor),
    ]
    if isinstance(actor, User) and actor.role == "guest":
        from app.authorization.experience_access import guest_catalogue_available

        filters.append(guest_catalogue_available("business_term"))
    if kinds:
        filters.append(BusinessTerm.kind.in_(kinds))
    if owner_id is not None:
        filters.append(BusinessTerm.business_term_owner_id == owner_id)
    if status is not None:
        filters.append(BusinessTerm.status == status)
    total = (
        db.scalar(select(func.count()).select_from(BusinessTerm).where(*filters)) or 0
    )
    statement = (
        select(BusinessTerm)
        .where(*filters)
        .options(reference_read_options(actor))
        .order_by(BusinessTerm.name, BusinessTerm.id)
        .offset(offset)
        .limit(limit)
    )
    return list(db.scalars(statement).all()), total
