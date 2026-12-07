"""Import one shared business meaning into an independently governed Collection context."""

from fastapi import HTTPException
from sqlalchemy import Select, func, null, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from app.audit.service import set_audit_actor
from app.authorization import policy
from app.authorization.contribution_capabilities import contributing_domains
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    TERM_SUBJECTS,
    require_contribution,
    require_resource_contribution,
    term_destination_scope,
)
from app.authorization.domain_scope import responsibility_in_domain
from app.business_terms import repository, service
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import (
    BusinessReferenceTarget,
    BusinessReferenceTargets,
    BusinessTermKind,
    CollectionReferenceImportResult,
)
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.glossaries.repository import reference_visibility_clause
from app.glossaries.service import get_readable_glossary
from app.users.model import User


def _writable_targets(actor: User, kinds: set[BusinessTermKind]) -> Select:
    # Match creation governance, including both contribution groups when converting a Glossary.
    statement = select(Glossary.id).where(
        *(
            contributing_domains(TERM_SUBJECTS[kind], Glossary.domain_id.expression)
            for kind in sorted(kinds)
        ),
        or_(
            Glossary.is_collection.is_(True),
            contributing_domains(CS.GLOSSARY, Glossary.domain_id.expression),
        ),
    )
    if not policy.is_admin(actor):
        statement = statement.where(
            responsibility_in_domain(actor, Glossary.domain_id.expression)
        )
    return statement


def _target_ids(source: BusinessTerm, actor: User) -> Select:
    # A single-concept import hides its authority and any existing local reference.
    return _writable_targets(actor, {source.kind}).where(
        Glossary.id != source.glossary_id,
        ~select(BusinessTerm.id)
        .where(
            BusinessTerm.glossary_id == Glossary.id,
            BusinessTerm.referenced_business_concept_id == source.id,
        )
        .exists(),
    )


def _source(db: Session, term_id: int, actor: User) -> BusinessTerm:
    source = service.readable_term(db, term_id, actor).effective_concept
    service.require_active(source)
    if source.kind not in ("business_object", "business_attribute"):
        raise HTTPException(
            422, "Only Business Objects and Business Attributes can be imported"
        )
    return source


def reference_available(db: Session, term_id: int, actor: User) -> bool:
    # Availability is an existence probe, not a download of the destination catalogue.
    term = service.readable_term(db, term_id, actor)
    if (
        actor.is_disabled
        or term.is_imported
        or term.archived
        or term.kind not in ("business_object", "business_attribute")
    ):
        return False
    return db.scalar(_target_ids(term, actor).limit(1)) is not None


def list_reference_targets(
    db: Session,
    term_id: int,
    actor: User,
    search: str,
    offset: int,
    limit: int,
) -> BusinessReferenceTargets:
    # Scalar joins keep pagination and all display metadata bounded to two catalogue queries.
    source = _source(db, term_id, actor)
    eligible = _target_ids(source, actor)
    if actor.is_disabled:
        raise HTTPException(403, "Disabled users cannot create virtual references")
    return _target_page(db, eligible, search, offset, limit)


def _target_page(
    db: Session, eligible: Select, search: str, offset: int, limit: int
) -> BusinessReferenceTargets:
    # Single and Collection-wide imports share bounded destination metadata and ordering.
    if search.strip():
        eligible = eligible.where(
            Glossary.name.icontains(search.strip(), autoescape=True)
        )
    total = db.scalar(select(func.count()).select_from(eligible.subquery())) or 0
    rows = db.execute(
        select(
            Glossary.id,
            Glossary.name,
            Domain.id.label("domain_id"),
            Domain.name.label("domain_name"),
            User.id.label("owner_id"),
            func.coalesce(
                func.nullif(
                    func.trim(
                        func.concat(
                            func.coalesce(User.firstname, ""),
                            " ",
                            func.coalesce(User.lastname, ""),
                        )
                    ),
                    "",
                ),
                User.username,
            ).label("owner_name"),
            Glossary.status.label("visibility"),
        )
        .join(Domain, Domain.id == Glossary.domain_id)
        .join(User, User.id == Glossary.glossary_owner_id)
        .where(Glossary.id.in_(eligible))
        .order_by(func.lower(Glossary.name), Glossary.id)
        .offset(offset)
        .limit(limit)
    ).mappings()
    return BusinessReferenceTargets(
        items=[BusinessReferenceTarget.model_validate(row) for row in rows], total=total
    )


def _collection_sources(
    db: Session, collection_id: int, actor: User
) -> list[BusinessTerm]:
    # Resolve local references directly to readable authorities without copying local definitions.
    if actor.is_disabled:
        raise HTTPException(403, "Disabled users cannot create virtual references")
    get_readable_glossary(db, collection_id, actor)
    candidates = db.scalars(
        select(BusinessTerm)
        .where(
            BusinessTerm.glossary_id == collection_id,
            BusinessTerm.kind.in_(("business_object", "business_attribute")),
            BusinessTerm.current.is_(True),
            BusinessTerm.archived.is_(False),
            reference_visibility_clause(actor),
        )
        .order_by(BusinessTerm.id)
    )
    sources = {term.effective_concept.id: term.effective_concept for term in candidates}
    return [sources[identity] for identity in sorted(sources)]


def list_collection_reference_targets(
    db: Session,
    collection_id: int,
    actor: User,
    search: str,
    offset: int,
    limit: int,
) -> BusinessReferenceTargets:
    # Partly adopted Collections remain eligible; fully adopted destinations need no import.
    sources = _collection_sources(db, collection_id, actor)
    if not sources:
        return BusinessReferenceTargets(items=[], total=0)
    authority = aliased(BusinessTerm)
    reference = aliased(BusinessTerm)
    missing = (
        select(authority.id)
        .where(
            authority.id.in_([source.id for source in sources]),
            authority.glossary_id != Glossary.id,
            ~select(reference.id)
            .where(
                reference.glossary_id == Glossary.id,
                reference.referenced_business_concept_id == authority.id,
            )
            .correlate(Glossary, authority)
            .exists(),
        )
        .correlate(Glossary)
        .exists()
    )
    eligible = _writable_targets(actor, {source.kind for source in sources}).where(
        Glossary.id != collection_id, missing
    )
    return _target_page(db, eligible, search, offset, limit)


def create_reference(
    db: Session,
    collection_id: int,
    source_id: int,
    actor: User,
    *,
    commit: bool = True,
) -> BusinessTerm:
    # Source readability is required even when an existing local import is used as the import candidate.
    set_audit_actor(db, actor)
    collection = get_readable_glossary(db, collection_id, actor)
    if not policy.can_manage_glossary(db, collection, actor):
        raise HTTPException(
            403, "You cannot import business concepts into this Collection"
        )
    repository.lock_glossary(db, collection_id)
    candidate = service.readable_term(db, source_id, actor)
    source = service.load_for_update(db, candidate.effective_concept.id, actor)
    service.require_active(source)
    if source.kind not in ("business_object", "business_attribute"):
        raise HTTPException(
            422, "Only Business Objects and Business Attributes can be imported"
        )
    if source.glossary_id == collection_id:
        raise HTTPException(
            422, "A concept cannot be imported into its authoritative Collection"
        )
    require_contribution(
        db,
        actor,
        authorized=True,
        action=CA.CREATE,
        scopes=[term_destination_scope(db, collection_id, source.kind)],
    )
    existing = db.scalar(
        select(BusinessTerm.id).where(
            BusinessTerm.glossary_id == collection_id,
            BusinessTerm.referenced_business_concept_id == source.id,
        )
    )
    if existing is not None:
        raise HTTPException(
            409,
            "This business concept already has a virtual reference in the selected glossary.",
        )
    service._mark_collection(db, collection_id, actor)
    reference = BusinessTerm(
        glossary_id=collection_id,
        kind=source.kind,
        referenced_business_concept_id=source.id,
        referenced_concept=source,
        _name=null(),
        _definition=null(),
        _status=null(),
        _business_term_owner_id=null(),
        _archived=null(),
        _current=null(),
        _version=null(),
    )
    db.add(reference)
    try:
        if commit:
            db.commit()
        else:
            db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "The business reference conflicts with another change"
        ) from None
    if commit:
        db.refresh(reference)
    return reference


def create_collection_references(
    db: Session, collection_id: int, source_collection_id: int, actor: User
) -> CollectionReferenceImportResult:
    # One transaction and the destination lock prevent partial imports and duplicate retries.
    set_audit_actor(db, actor)
    try:
        if collection_id == source_collection_id:
            raise HTTPException(422, "Select a different target Collection")
        collection = get_readable_glossary(db, collection_id, actor)
        if actor.is_disabled or not policy.can_manage_glossary(db, collection, actor):
            raise HTTPException(
                403, "You cannot import business concepts into this Collection"
            )
        repository.lock_glossary(db, collection_id)
        sources = _collection_sources(db, source_collection_id, actor)
        if not sources:
            raise HTTPException(
                422, "The source Collection has no eligible Objects or Attributes"
            )
        kinds: set[BusinessTermKind] = {source.kind for source in sources}
        require_contribution(
            db,
            actor,
            authorized=True,
            action=CA.CREATE,
            scopes=[
                term_destination_scope(db, collection_id, kind)
                for kind in sorted(kinds)
            ],
        )
        existing = set(
            db.scalars(
                select(BusinessTerm.referenced_business_concept_id).where(
                    BusinessTerm.glossary_id == collection_id,
                    BusinessTerm.referenced_business_concept_id.in_(
                        [source.id for source in sources]
                    ),
                )
            )
        )
        created = 0
        for source in sources:
            # Native meanings and local references already in the destination remain untouched.
            if source.id in existing or source.glossary_id == collection_id:
                continue
            create_reference(db, collection_id, source.id, actor, commit=False)
            created += 1
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "The Collection import conflicts with another change"
        ) from None
    return CollectionReferenceImportResult(
        created_count=created, skipped_count=len(sources) - created
    )


def remove_reference(
    db: Session, term_id: int, actor: User, expected_version: int | None
) -> None:
    # Restrictive foreign keys retain every relationship, mapping and review package instead of cascading.
    set_audit_actor(db, actor)
    term = service.load_for_update(db, term_id, actor)
    service.require_manage(db, term, actor)
    if not term.is_imported:
        raise HTTPException(
            422, "Only imported business references can be removed here"
        )
    service._check_version(term, expected_version)
    require_resource_contribution(db, actor, term, CA.DELETE)
    try:
        db.delete(term)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409,
            "The imported reference is used by catalogue records or retained review history",
        ) from None


def update_definition(
    db: Session,
    term_id: int,
    definition: str,
    actor: User,
    expected_version: int | None,
) -> BusinessTerm:
    # Local stewardship never grants permission to change the authoritative original.
    set_audit_actor(db, actor)
    term = service.load_for_update(db, term_id, actor)
    service.require_manage(db, term, actor)
    if not term.is_imported:
        raise HTTPException(422, "Only virtual references can be edited here")
    service._check_version(term, expected_version)
    service.require_active(term)
    require_resource_contribution(db, actor, term)
    term.reference_definition = definition
    term.row_version += 1
    service._commit(db)
    db.refresh(term)
    return term
