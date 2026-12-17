"""Persistence for business terms and their immutable revisions."""

from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.authorization.principal import Principal
from app.business_terms.models.revision import (
    BusinessTermRevision,
    BusinessTermRevisionProperty,
)
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import BusinessTermKind
from app.core.database.expressions import escape_like_literal
from app.glossaries.model import Glossary
from app.glossaries.repository import reference_read_options, restrict_to_visible
from app.tags.entity_types import TagEntityType
from app.tags.filtering import TagFilter, tag_predicate
from app.users.model import User


def get_owner(db: Session, owner_id: int) -> User | None:
    return db.get(User, owner_id)


def insert_term(db: Session, term: BusinessTerm) -> None:
    db.add(term)
    db.flush()


def list_terms(
    db: Session,
    user: User,
    glossary_id: int | None,
    q: str | None,
    archived: bool | None,
    offset: int,
    limit: int,
    tag_filter: TagFilter | None = None,
    exclude_term_id: int | None = None,
    glossary_ids: set[int] | None = None,
    kinds: list[BusinessTermKind] | None = None,
    origins: list[Literal["local", "imported"]] | None = None,
) -> list[BusinessTerm]:
    statement = restrict_to_visible(
        select(BusinessTerm).join(Glossary, BusinessTerm.glossary_id == Glossary.id),
        user,
    )
    if user.role == "guest":
        from app.authorization.experience_access import guest_catalogue_available

        statement = statement.where(guest_catalogue_available("business_term"))
    # Apply Tag matching inside the visible catalogue query before pagination.
    if tag_filter and tag_filter.ids:
        statement = statement.where(
            tag_predicate(
                TagEntityType.BUSINESS_TERM, BusinessTerm.id.expression, tag_filter
            )
        )
    # Scope filtering happens before pagination; relationship selectors omit it to retain every kind.
    if kinds:
        statement = statement.where(BusinessTerm.kind.in_(kinds))
    if origins and len(set(origins)) == 1:
        imported = BusinessTerm.referenced_business_concept_id.is_not(None)
        statement = statement.where(imported if origins[0] == "imported" else ~imported)
    if glossary_id is not None:
        statement = statement.where(BusinessTerm.glossary_id == glossary_id)
    if glossary_ids is not None:
        statement = statement.where(BusinessTerm.glossary_id.in_(glossary_ids))
    if exclude_term_id is not None:
        statement = statement.where(BusinessTerm.id != exclude_term_id)
    if archived is not None:
        statement = statement.where(BusinessTerm.archived.is_(archived))
    if q:
        escaped = escape_like_literal(q)
        statement = statement.where(
            BusinessTerm.name.ilike(f"%{escaped}%", escape="\\")
        )
    order = (BusinessTerm.name, BusinessTerm.id) if q else (BusinessTerm.id,)
    return list(
        db.scalars(statement.order_by(*order).offset(offset).limit(limit)).all()
    )


def get_term(
    db: Session, term_id: int, actor: Principal | None = None
) -> BusinessTerm | None:
    return db.get(
        BusinessTerm,
        term_id,
        options=[reference_read_options(actor)] if actor is not None else [],
    )


def lock_glossary(db: Session, glossary_id: int) -> Glossary | None:
    # A Glossary lock serializes hierarchy edits that could otherwise form a concurrent cycle.
    return db.scalar(
        select(Glossary)
        .where(Glossary.id == glossary_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def lock_term(
    db: Session, term_id: int, actor: Principal | None = None
) -> BusinessTerm | None:
    # Serialises writers per term and refreshes any stale identity-map state.
    return db.scalar(
        select(BusinessTerm)
        .where(BusinessTerm.id == term_id)
        .options(*([reference_read_options(actor)] if actor is not None else []))
        .with_for_update(of=BusinessTerm)
        .execution_options(populate_existing=True)
    )


def get_revision(
    db: Session, term_id: int, revision_id: int
) -> BusinessTermRevision | None:
    return db.scalar(
        select(BusinessTermRevision).where(
            BusinessTermRevision.business_term_id == term_id,
            BusinessTermRevision.id == revision_id,
        )
    )


def latest_revision(db: Session, term_id: int) -> BusinessTermRevision | None:
    return db.scalar(
        select(BusinessTermRevision)
        .where(BusinessTermRevision.business_term_id == term_id)
        .order_by(BusinessTermRevision.revision_number.desc())
        .limit(1)
    )


def list_revisions(
    db: Session, term_id: int, published_only: bool
) -> list[BusinessTermRevision]:
    statement = select(BusinessTermRevision).where(
        BusinessTermRevision.business_term_id == term_id
    )
    if published_only:
        statement = statement.where(BusinessTermRevision.published_at.is_not(None))
    return list(
        db.scalars(statement.order_by(BusinessTermRevision.revision_number.desc()))
    )


def get_properties(db: Session, revision_id: int) -> list[BusinessTermRevisionProperty]:
    return list(
        db.scalars(
            select(BusinessTermRevisionProperty)
            .where(BusinessTermRevisionProperty.revision_id == revision_id)
            .order_by(BusinessTermRevisionProperty.ordinal)
        )
    )


def insert_revision(
    db: Session,
    term: BusinessTerm,
    *,
    parent: BusinessTermRevision | None,
    name: str,
    definition: str,
    change_reason: str | None,
    state: str,
    properties: list[tuple[str, str]],
    actor_id: int | None = None,
    creator_application_id: int | None = None,
    creator_agent_id: int | None = None,
    publisher_application_id: int | None = None,
    published_at=None,
    kind: BusinessTermKind | None = None,
) -> BusinessTermRevision:
    # Imported meaning records its verified application, never the accountable human owner.
    if (
        sum(
            value is not None
            for value in (actor_id, creator_application_id, creator_agent_id)
        )
        != 1
    ):
        raise ValueError("A revision requires exactly one creator actor")
    if publisher_application_id is not None and (
        state != "published" or actor_id is not None
    ):
        raise ValueError("Application publisher requires application publication")
    number = (
        db.scalar(
            select(func.max(BusinessTermRevision.revision_number)).where(
                BusinessTermRevision.business_term_id == term.id
            )
        )
        or 0
    ) + 1
    revision = BusinessTermRevision(
        business_term_id=term.id,
        kind=kind or (parent.kind if parent else term.kind),
        revision_number=number,
        parent_revision_id=parent.id if parent else None,
        name=name,
        definition=definition,
        change_reason=change_reason,
        state=state,
        created_by_id=actor_id,
        creator_application_id=creator_application_id,
        creator_agent_id=creator_agent_id,
        publisher_application_id=publisher_application_id,
        published_by_id=actor_id if state == "published" else None,
        published_at=published_at,
    )
    db.add(revision)
    db.flush()
    for ordinal, (prop_name, prop_value) in enumerate(properties, start=1):
        db.add(
            BusinessTermRevisionProperty(
                revision_id=revision.id,
                ordinal=ordinal,
                name=prop_name,
                value=prop_value,
            )
        )
    db.flush()
    return revision


def insert_context_revision(
    db: Session, term: BusinessTerm, actor_id: int, reason: str
) -> BusinessTermRevision:
    # Reuse the local review chain without copying the authoritative name, definition or properties.
    previous = latest_revision(db, term.id)
    revision = BusinessTermRevision(
        business_term_id=term.id,
        kind=term.kind,
        revision_number=previous.revision_number + 1 if previous else 1,
        parent_revision_id=previous.id if previous else None,
        is_context_only=True,
        state="draft",
        change_reason=reason,
        created_by_id=actor_id,
    )
    db.add(revision)
    db.flush()
    return revision
