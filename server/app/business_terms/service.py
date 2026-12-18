"""Application rules for term identity, revisions, publication and archiving.

Definitions
-----------
* A ``business_term`` row is the stable identity (id, owning glossary, owner).
* Content lives in immutable ``business_term_revision`` rows. The two pointers
  ``published_revision_id`` and ``working_revision_id`` are the single source of
  truth for what is "current": the published revision is what readers see and
  the working revision is a separate draft.
* ``name``, ``definition``, ``status``, ``version`` and ``current`` on the term are
  a server-maintained projection of the revision readers are served (published
  if present, otherwise the working draft). ``version`` is that revision's
  number and ``current`` is true when a revision pointer exists.
* ``archived`` is the authoritative archive flag; history is always kept.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from fastapi import (
    HTTPException,
)
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Load, Session, joinedload, raiseload

import app.glossaries.repository as glossary_repository
import app.glossaries.service as glossary_service
import app.relationships.lifecycle as relationship_lifecycle
from app.activity.service import record_marketplace_view
from app.audit.service import set_audit_actor
from app.authorization import policy
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    require_contribution,
    require_resource_contribution,
    term_destination_scope,
)
from app.authorization.principal import AgentPrincipal, ApplicationPrincipal, Principal
from app.business_terms import repository
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import (
    BusinessTermCreate,
    BusinessTermKind,
    BusinessTermSearchResult,
    RevisionDetailResponse,
    RevisionSummaryResponse,
    SourceCollection,
    TermProperty,
    WorkingRevisionWrite,
)
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.relationships import repository as relationship_repository
from app.semantic_index.indexing import catalogue
from app.semantic_index.model import SemanticEntityType as SemanticEntity
from app.tags.filtering import TagFilter
from app.users.model import User

Content = tuple[str, str, list[tuple[str, str]]]


def etag_for(term: BusinessTerm) -> str:
    return f'"{term.row_version}"'


def parse_if_match(value: str | None) -> int | None:
    if value is None:
        return None
    match = re.fullmatch(r'\s*(?:W/)?"?(\d+)"?\s*', value)
    if match is None:
        raise HTTPException(status_code=400, detail="Malformed If-Match header")
    return int(match.group(1))


def can_manage(db: Session, term: BusinessTerm, user: Principal) -> bool:
    return policy.can_manage_business_term(db, term, user)


def require_manage(db: Session, term: BusinessTerm, user: User) -> None:
    if not can_manage(db, term, user):
        raise HTTPException(
            status_code=403, detail="You cannot manage this business term"
        )


def require_publication_authority(db: Session, term: BusinessTerm, user: User) -> None:
    if not policy.can_publish_business_term(db, term, user):
        raise HTTPException(
            status_code=403, detail="You cannot publish or archive this business term"
        )


def authorize_publication(
    db: Session, term: BusinessTerm, revision: BusinessTermRevision, actor: User
) -> None:
    """Integration point for exact-revision review.

    Publication requires domain publication authority or an admin. A review
    workflow should approve ``revision.id`` (never "the latest draft") here and
    raise HTTPException otherwise; publish() already requires the exact id.
    """
    require_publication_authority(db, term, actor)


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="Business term could not be saved"
        ) from None


def require_readable_source(db: Session, term: BusinessTerm, actor: Principal) -> None:
    # Local Collection access never grants access to a private authoritative meaning.
    if term.is_imported:
        glossary_service.get_readable_glossary(
            db, term.effective_concept.glossary_id, actor
        )


def load_for_update(db: Session, term_id: int, actor: User) -> BusinessTerm:
    term = repository.lock_term(db, term_id, actor)
    if term is None:
        raise HTTPException(status_code=404, detail="Business term not found")
    glossary_service.get_readable_glossary(db, term.glossary_id, actor)
    require_readable_source(db, term, actor)
    return term


def require_native(term: BusinessTerm) -> None:
    # Local maintainers may review relationships, never change the source's governed meaning.
    if term.is_imported:
        raise HTTPException(
            422, "Imported business meaning is managed in its authoritative Collection"
        )


def check_version(term: BusinessTerm, expected: int | None) -> None:
    # All editing channels must target the exact current Term state.
    if expected is None:
        raise HTTPException(
            status_code=428, detail="If-Match header with the term ETag is required"
        )
    if term.row_version != expected:
        raise HTTPException(
            status_code=412, detail="Business term was changed by someone else"
        )


def require_active(term: BusinessTerm) -> None:
    if term.archived:
        raise HTTPException(
            status_code=409, detail="Business term is archived; restore it first"
        )


def _project(
    term: BusinessTerm,
    published: BusinessTermRevision | None,
    working: BusinessTermRevision | None,
) -> None:
    if term.is_imported:
        term.row_version += 1
        return
    served = published or working
    if served is not None:
        term.name = served.name
        term.definition = served.definition
        term.kind = served.kind
        term.version = served.revision_number
        term.status = "published" if published else "draft"
        term.current = True
    term.row_version += 1


def ensure_working_revision(
    db: Session, term: BusinessTerm, actor: User, reason: str
) -> None:
    """Open a working revision for a change that is not a content edit.

    Relationship edits are part of the reviewed package, so they always need a
    working revision to travel with. Content is copied from the published one.
    """
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    require_resource_contribution(db, actor, term)
    published, working = _pointer_revisions(db, term)
    if working is not None:
        require_resource_contribution(
            db,
            actor,
            term,
            destination=term_destination_scope(db, term.glossary_id, working.kind),
        )
    if working is None:
        if term.is_imported:
            revision = repository.insert_context_revision(db, term, actor.id, reason)
            term.working_revision_id = revision.id
            term.row_version += 1
            db.flush()
            return
        if published is None:
            raise HTTPException(
                status_code=409, detail="Business term has no content revision"
            )
        revision = repository.insert_revision(
            db,
            term,
            parent=published,
            name=published.name,
            definition=published.definition,
            change_reason=reason,
            state="draft",
            properties=_content_of(db, published)[2],
            actor_id=actor.id,
        )
        term.working_revision_id = revision.id
        db.flush()
        working = revision
    _project(term, published, working)


def _pointer_revisions(
    db: Session, term: BusinessTerm
) -> tuple[BusinessTermRevision | None, BusinessTermRevision | None]:
    published = (
        repository.get_revision(db, term.id, term.published_revision_id)
        if term.published_revision_id
        else None
    )
    working = (
        repository.get_revision(db, term.id, term.working_revision_id)
        if term.working_revision_id
        else None
    )
    return published, working


def _content_of(db: Session, revision: BusinessTermRevision) -> Content:
    properties = [(p.name, p.value) for p in repository.get_properties(db, revision.id)]
    return revision.name, revision.definition, properties


def _normalise(properties: list[TermProperty]) -> list[tuple[str, str]]:
    return [(p.name, p.value) for p in properties]


def validate_owner_reference(db: Session, owner_id: int) -> None:
    if repository.get_owner(db, owner_id) is None:
        raise HTTPException(
            status_code=422, detail="Business term owner must be an existing user"
        )


def _check_owner_assignment(owner_id: int, actor: User) -> None:
    if not policy.is_admin(actor) and owner_id != actor.id:
        raise HTTPException(
            status_code=403,
            detail="You can only assign yourself as business term owner",
        )


def validate_owner_change(db: Session, owner_id: int, actor: User) -> None:
    # Bulk previews and ordinary edits share the administrator-only reassignment rule.
    if not policy.is_admin(actor):
        raise HTTPException(403, "Only admins can change business term ownership")
    validate_owner_reference(db, owner_id)


def stage_draft_term(
    db: Session,
    data: BusinessTermCreate,
    actor: User | ApplicationPrincipal | AgentPrincipal,
    parent: BusinessTerm | None = None,
) -> BusinessTerm:
    # Checked callers supply validated ownership and parent scope; all channels create the same first draft revision.
    term = BusinessTerm(
        glossary_id=data.glossary_id,
        kind=data.kind,
        parent_id=data.parent_id,
        parent=parent,
        current=True,
        version=1,
        row_version=1,
        archived=False,
        name=data.name,
        definition=data.definition,
        status="draft",
        business_term_owner_id=data.business_term_owner_id,
    )
    repository.insert_term(db, term)
    revision = repository.insert_revision(
        db,
        term,
        parent=None,
        name=data.name,
        definition=data.definition,
        change_reason=None,
        state="draft",
        properties=_normalise(data.properties),
        actor_id=actor.id if isinstance(actor, User) else None,
        creator_application_id=actor.application_id
        if isinstance(actor, ApplicationPrincipal)
        else None,
        creator_agent_id=actor.agent_id if isinstance(actor, AgentPrincipal) else None,
        published_at=None,
    )
    term.working_revision_id = revision.id
    db.flush()
    return term


def create_term(
    db: Session,
    data: BusinessTermCreate,
    actor: User,
    *,
    commit: bool = True,
) -> BusinessTerm:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    # Keep the validated parent domain stable until this new concept commits.
    repository.lock_glossary(db, data.glossary_id)
    parent = validate_creation(db, data, actor)
    require_contribution(
        db,
        actor,
        authorized=True,
        action=CA.CREATE,
        scopes=[term_destination_scope(db, data.glossary_id, data.kind)],
    )
    if data.kind != "business_term":
        _mark_collection(db, data.glossary_id, actor)
    try:
        term = stage_draft_term(db, data, actor, parent)
        # Immediate publication follows the same authority and history rules as later publication.
        if data.status == "published":
            _publish_working(db, term, actor)
    except HTTPException:
        # A rejected publication must not leave a newly created identity or draft behind.
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="Business term could not be saved"
        ) from None
    if commit:
        _commit(db)
        db.refresh(term)
    return term


def validate_creation(
    db: Session, data: BusinessTermCreate, actor: User
) -> BusinessTerm | None:
    # Preview callers share creation authority and ownership checks without allocating a term or revision.
    _check_owner_assignment(data.business_term_owner_id, actor)
    glossary = glossary_repository.get_glossary(db, data.glossary_id)
    if glossary is None or not glossary_service.can_read(db, glossary, actor):
        raise HTTPException(
            status_code=422, detail="Glossary must be an existing glossary"
        )
    if not policy.can_create_business_term(db, glossary, actor):
        raise HTTPException(
            status_code=403, detail="You cannot create a business term in this domain"
        )
    validate_owner_reference(db, data.business_term_owner_id)
    return validate_parent(db, data.glossary_id, data.parent_id, actor)


def validate_parent(
    db: Session,
    glossary_id: int,
    parent_id: int | None,
    actor: User,
    term_id: int | None = None,
) -> BusinessTerm | None:
    """Keep the one-parent hierarchy inside a Glossary and free of cycles."""
    if parent_id is None:
        return None

    parent = repository.lock_term(db, parent_id, actor)
    if parent is None:
        raise HTTPException(
            status_code=422, detail="Parent business term must be an existing term"
        )
    if parent.glossary_id != glossary_id:
        raise HTTPException(
            status_code=422,
            detail="Parent business term must belong to the same glossary",
        )

    visited: set[int] = set()
    current: BusinessTerm | None = parent
    while current is not None:
        if current.id in visited:
            raise HTTPException(
                status_code=409,
                detail="Existing business term hierarchy contains a cycle",
            )
        visited.add(current.id)
        if current.id == term_id:
            raise HTTPException(
                status_code=422,
                detail="A business term cannot be placed beneath one of its descendants",
            )
        current = (
            repository.lock_term(db, current.parent_id, actor)
            if current.parent_id is not None
            else None
        )
    return parent


def _mark_collection(db: Session, glossary_id: int, actor: User) -> None:
    # Keep Collection intent even after its last Object or Attribute becomes a general term.
    glossary = repository.lock_glossary(db, glossary_id)
    if glossary is not None and not glossary.is_collection:
        # Creating the first Object converts the container too; neither its existing nor proposed group may be bypassed.
        require_resource_contribution(
            db,
            actor,
            glossary,
            destination=ContributionScope(CS.COLLECTION, glossary.domain_id),
        )
        glossary.is_collection = True


def _save_working(
    db: Session,
    term: BusinessTerm,
    name: str,
    definition: str,
    properties: list[tuple[str, str]],
    reason: str | None,
    actor: User | ApplicationPrincipal | AgentPrincipal,
    kind: BusinessTermKind | None = None,
) -> BusinessTermRevision | None:
    """Create the next draft revision unless it equals the content already served.

    Returns the working revision, or None when no draft is needed.
    """
    published, working = _pointer_revisions(db, term)
    base = working or published
    new_content = (name, definition, properties)
    selected_kind = kind or (base.kind if base else term.kind)
    if (
        base is not None
        and _content_of(db, base) == new_content
        and base.kind == selected_kind
    ):
        return working
    parent = base or repository.latest_revision(db, term.id)
    revision = repository.insert_revision(
        db,
        term,
        parent=parent,
        name=name,
        definition=definition,
        change_reason=reason,
        kind=selected_kind,
        state="draft",
        properties=properties,
        actor_id=actor.id if isinstance(actor, User) else None,
        creator_application_id=actor.application_id
        if isinstance(actor, ApplicationPrincipal)
        else None,
        creator_agent_id=actor.agent_id if isinstance(actor, AgentPrincipal) else None,
    )
    if working is not None:
        working.state = "superseded"
    term.working_revision_id = revision.id
    db.flush()
    return revision


def _validate_referenced_kind(
    db: Session, term: BusinessTerm, kind: BusinessTermKind | None
) -> None:
    # A draft created before the first import must not invalidate references when later published.
    if (
        kind is not None
        and kind != term.kind
        and db.scalar(
            select(BusinessTerm.id)
            .where(BusinessTerm.referenced_business_concept_id == term.id)
            .limit(1)
        )
        is not None
    ):
        raise HTTPException(
            409, "A concept imported by another Collection cannot change kind"
        )


def save_working_revision(
    db: Session,
    term_id: int,
    data: WorkingRevisionWrite,
    actor: User,
    expected_version: int | None,
    *,
    commit: bool = True,
) -> BusinessTerm:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    if "parent_id" in data.model_fields_set or data.kind is not None:
        existing = repository.get_term(db, term_id, actor)
        if existing is None:
            raise HTTPException(status_code=404, detail="Business term not found")
        glossary_service.get_readable_glossary(db, existing.glossary_id, actor)
        require_manage(db, existing, actor)
        # A same-parent request can still be stale, so hierarchy writes always serialize by Glossary.
        repository.lock_glossary(db, existing.glossary_id)
    term = load_for_update(db, term_id, actor)
    require_manage(db, term, actor)
    require_native(term)
    check_version(term, expected_version)
    require_active(term)
    _validate_referenced_kind(db, term, data.kind)
    _, existing_working = _pointer_revisions(db, term)
    if existing_working is not None:
        require_resource_contribution(
            db,
            actor,
            term,
            destination=term_destination_scope(
                db, term.glossary_id, existing_working.kind
            ),
        )
    require_resource_contribution(
        db,
        actor,
        term,
        destination=term_destination_scope(
            db,
            term.glossary_id,
            data.kind or (existing_working.kind if existing_working else term.kind),
        ),
    )
    if "parent_id" in data.model_fields_set:
        term.parent = validate_parent(
            db, term.glossary_id, data.parent_id, actor, term.id
        )
        term.parent_id = data.parent_id
    if data.business_term_owner_id is not None:
        validate_owner_change(db, data.business_term_owner_id, actor)
        term.business_term_owner_id = data.business_term_owner_id
    if data.kind not in (None, "business_term"):
        _mark_collection(db, term.glossary_id, actor)
    stage_working_content(db, term, data, actor)
    if commit:
        _commit(db)
        db.refresh(term)
    else:
        db.flush()
    return term


def stage_working_content(
    db: Session,
    term: BusinessTerm,
    data: WorkingRevisionWrite,
    actor: User | ApplicationPrincipal | AgentPrincipal,
) -> None:
    # Checked authors share immutable revision creation and the published-first projection.
    _save_working(
        db,
        term,
        data.name,
        data.definition,
        _normalise(data.properties),
        data.change_reason,
        actor,
        data.kind,
    )
    published, working = _pointer_revisions(db, term)
    _project(term, published, working)


def _publish_working(db: Session, term: BusinessTerm, actor: User) -> None:
    # Publication changes governed content even when its working revision was saved earlier.
    _, working = _pointer_revisions(db, term)
    if working is None:
        raise HTTPException(status_code=409, detail="There is no working draft")
    publish_content_revision(db, term, working, actor)


def publish_content_revision(
    db: Session,
    term: BusinessTerm,
    working: BusinessTermRevision,
    actor: User | ApplicationPrincipal | AgentPrincipal,
) -> None:
    # Checked publishers commit the same exact immutable content revision and catalogue projection.
    if term.working_revision_id != working.id or working.business_term_id != term.id:
        raise HTTPException(
            409, "Revision is not the current working draft of this term"
        )
    published, _ = _pointer_revisions(db, term)
    _validate_referenced_kind(db, term, working.kind)
    if isinstance(actor, User):
        # Preserve the existing human publication authority and validation order.
        authorize_publication(db, term, working, actor)
    require_resource_contribution(
        db,
        actor,
        term,
        CA.PUBLISH,
        destination=term_destination_scope(db, term.glossary_id, working.kind),
    )
    # Shared Product links cannot be activated through Term publication while Product contributions are paused.
    if isinstance(actor, User):
        relationship_lifecycle.require_product_link_contributions(db, term, actor)
    else:
        relationship_lifecycle.require_content_only_publication(db, term)
    if published is not None:
        published.state = "superseded"
    working.state = "published"
    working.published_by_id = actor.id if isinstance(actor, User) else None
    working.publisher_application_id = (
        actor.application_id if isinstance(actor, ApplicationPrincipal) else None
    )
    # Publication is attributed to the independently authorized agent, never its issuer or the human owner.
    working.publisher_agent_id = (
        actor.agent_id if isinstance(actor, AgentPrincipal) else None
    )
    working.published_at = datetime.now(UTC).replace(tzinfo=None)
    term.published_revision_id = working.id
    term.working_revision_id = None
    db.flush()
    if isinstance(actor, User):
        relationship_lifecycle.publish_changes(db, term, working, actor.id)
    _project(term, working, None)
    catalogue.entities_changed(db, [(SemanticEntity.BUSINESS_TERM, term.id)])


def publish_working_revision(
    db: Session,
    term_id: int,
    revision_id: int,
    actor: User,
    expected_version: int | None,
    *,
    commit: bool = True,
) -> BusinessTerm:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    existing = readable_term(db, term_id, actor)
    repository.lock_glossary(db, existing.glossary_id)
    term = load_for_update(db, term_id, actor)
    require_manage(db, term, actor)
    check_version(term, expected_version)
    require_active(term)
    if term.working_revision_id != revision_id:
        raise HTTPException(
            status_code=409,
            detail="Revision is not the current working draft of this term",
        )
    _publish_working(db, term, actor)
    if commit:
        _commit(db)
        db.refresh(term)
    else:
        db.flush()
    return term


def discard_working_revision(
    db: Session, term_id: int, actor: User, expected_version: int | None
) -> BusinessTerm:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    term = load_for_update(db, term_id, actor)
    require_manage(db, term, actor)
    check_version(term, expected_version)
    require_active(term)
    published, working = _pointer_revisions(db, term)
    if working is None:
        raise HTTPException(status_code=404, detail="There is no working draft")
    if published is None and not term.is_imported:
        raise HTTPException(
            status_code=409,
            detail="Term was never published; archive it instead of discarding its draft",
        )
    require_resource_contribution(
        db,
        actor,
        term,
        CA.DISCARD_DRAFT,
        destination=term_destination_scope(db, term.glossary_id, working.kind),
    )
    # Discarding a shared working revision also changes its pending Product links.
    relationship_lifecycle.require_product_link_contributions(db, term, actor)
    working.state = "discarded"
    term.working_revision_id = None
    db.flush()
    relationship_lifecycle.discard_changes(db, term.id, actor.id)
    _project(term, published, None)
    _commit(db)
    db.refresh(term)
    return term


def set_archived(
    db: Session, term_id: int, archived: bool, actor: User, expected_version: int | None
) -> BusinessTerm:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    term = load_for_update(db, term_id, actor)
    require_publication_authority(db, term, actor)
    require_native(term)
    check_version(term, expected_version)
    require_resource_contribution(
        db, actor, term, CA.ARCHIVE if archived else CA.RESTORE
    )
    _, working = _pointer_revisions(db, term)
    if working is not None:
        require_resource_contribution(
            db,
            actor,
            term,
            CA.ARCHIVE if archived else CA.RESTORE,
            destination=term_destination_scope(db, term.glossary_id, working.kind),
        )
    term.archived = archived
    term.row_version += 1
    catalogue.entities_changed(db, [(SemanticEntity.BUSINESS_TERM, term.id)])
    _commit(db)
    db.refresh(term)
    return term


def _revision_detail(
    db: Session, revision: BusinessTermRevision
) -> RevisionDetailResponse:
    return RevisionDetailResponse(
        **RevisionSummaryResponse.model_validate(revision).model_dump(),
        definition=revision.definition,
        properties=[
            TermProperty.model_validate(p)
            for p in repository.get_properties(db, revision.id)
        ],
    )


def get_published_revision(
    db: Session, term_id: int, actor: User
) -> tuple[BusinessTerm, RevisionDetailResponse]:
    term = readable_term(db, term_id, actor)
    authoritative = term.effective_concept
    if authoritative.published_revision_id is None:
        raise HTTPException(status_code=404, detail="Business term is not published")
    revision = repository.get_revision(
        db, authoritative.id, authoritative.published_revision_id
    )
    if revision is None:
        raise HTTPException(status_code=404, detail="Published revision not found")
    return term, _revision_detail(db, revision)


def get_working_revision(
    db: Session, term_id: int, actor: User
) -> tuple[BusinessTerm, RevisionDetailResponse]:
    term = readable_term(db, term_id, actor)
    require_manage(db, term, actor)
    if term.working_revision_id is None:
        raise HTTPException(status_code=404, detail="There is no working draft")
    revision = repository.get_revision(db, term.id, term.working_revision_id)
    if revision is None:
        raise HTTPException(status_code=404, detail="Working revision not found")
    return term, _revision_detail(db, revision)


def list_revisions(
    db: Session, term_id: int, actor: User
) -> list[RevisionSummaryResponse]:
    term = readable_term(db, term_id, actor)
    revisions = repository.list_revisions(db, term.id, not can_manage(db, term, actor))
    return [RevisionSummaryResponse.model_validate(r) for r in revisions]


def get_revision(
    db: Session, term_id: int, revision_id: int, actor: User
) -> RevisionDetailResponse:
    term = readable_term(db, term_id, actor)
    revision = repository.get_revision(db, term.id, revision_id)
    if revision is None or (
        revision.published_at is None and not can_manage(db, term, actor)
    ):
        raise HTTPException(status_code=404, detail="Revision not found")
    return _revision_detail(db, revision)


@dataclass(frozen=True)
class ReadableTerm:
    """A local Term and the catalogue context authorized for its summary."""

    term: BusinessTerm
    glossary: Glossary
    domain: Domain | None
    owner: User


def readable_term_page(
    db: Session, term_ids: list[int], actor: Principal
) -> list[ReadableTerm]:
    # Search hits can disappear or lose access before their summaries are read.
    if not term_ids:
        return []
    local = Glossary.id == BusinessTerm.glossary_id
    visibility = glossary_repository.visibility_clause(actor)
    if visibility is not None:
        local = local & visibility
    # Check the authoritative Glossary too. Imported Terms keep their local
    # description and links but take their owner and revisions from the source.
    statement = (
        select(BusinessTerm, Glossary, Domain, User)
        .select_from(BusinessTerm)
        .outerjoin(Glossary, local)
        .outerjoin(Domain, Domain.id == Glossary.domain_id)
        .outerjoin(User, User.id == BusinessTerm.business_term_owner_id)
        .where(BusinessTerm.id.in_(term_ids))
        .options(
            glossary_repository.reference_read_options(actor),
            joinedload(BusinessTerm.referenced_concept),
            Load(User).load_only(User.id, User.firstname, User.lastname, User.username),
            raiseload("*"),
        )
        .execution_options(populate_existing=True)
    )
    rows = {row[0].id: row for row in db.execute(statement)}
    # Preserve search order and the single-Term errors instead of dropping stale hits.
    page = []
    for identity in term_ids:
        row = rows.get(identity)
        if row is None:
            raise HTTPException(status_code=404, detail="Business term not found")
        term, glossary, domain, owner = row
        if glossary is None:
            raise HTTPException(status_code=404, detail="Glossary not found")
        if owner is None or (term.is_imported and term.referenced_concept is None):
            raise HTTPException(status_code=404, detail="Business term not found")
        page.append(ReadableTerm(term, glossary, domain, owner))
    return page


def readable_term(db: Session, term_id: int, actor: Principal) -> BusinessTerm:
    term = repository.get_term(db, term_id, actor)
    if term is None:
        raise HTTPException(status_code=404, detail="Business term not found")
    glossary_service.get_readable_glossary(db, term.glossary_id, actor)
    require_readable_source(db, term, actor)
    return term


def list_business_terms(
    db: Session,
    current_user: User,
    glossary_id: int | None = None,
    q: str | None = None,
    archived: bool | None = None,
    offset: int = 0,
    limit: int = 100,
    tag_filter: TagFilter | None = None,
    exclude_term_id: int | None = None,
    compact: bool = False,
    kinds: list[BusinessTermKind] | None = None,
    origins: list[Literal["local", "imported"]] | None = None,
) -> list[BusinessTerm] | list[BusinessTermSearchResult]:
    terms = repository.list_terms(
        db,
        current_user,
        glossary_id,
        q,
        archived,
        offset,
        limit,
        tag_filter=tag_filter,
        exclude_term_id=exclude_term_id,
        kinds=kinds,
        origins=origins,
    )
    return (
        [
            BusinessTermSearchResult(
                id=term.id,
                glossary_id=term.glossary_id,
                name=term.name,
                definition_preview=(
                    term.definition[:140] + ("…" if len(term.definition) > 140 else "")
                ),
                is_imported=term.is_imported,
                referenced_business_concept_id=term.referenced_business_concept_id,
                source_collection=(
                    SourceCollection.model_validate(term.source_collection)
                    if term.source_collection is not None
                    else None
                ),
            )
            for term in terms
        ]
        if compact
        else terms
    )


def search_relationship_target_terms(
    db: Session,
    source_term_id: int,
    target_glossary_ids: list[int],
    query: str | None,
    archived: bool,
    offset: int,
    limit: int,
    actor: User,
    relationship_type_id: int | None,
) -> list[BusinessTerm]:
    source = readable_term(db, source_term_id, actor)
    require_active(source)
    source_glossary = glossary_repository.get_glossary(db, source.glossary_id)
    if source_glossary is None:
        raise HTTPException(status_code=404, detail="Glossary not found")

    # The source scope is implicit; every requested external glossary must be visible and eligible.
    external_glossary_ids = set(target_glossary_ids) - {source_glossary.id}
    eligible_glossary_ids = (
        glossary_repository.eligible_relationship_target_glossary_ids(
            db, actor, source_glossary, external_glossary_ids
        )
    )
    if eligible_glossary_ids != external_glossary_ids:
        raise HTTPException(
            status_code=422,
            detail="One or more selected glossaries are not available for relationships.",
        )

    allow_self = False
    if relationship_type_id is not None:
        relationship_type = relationship_repository.get_type(db, relationship_type_id)
        if (
            relationship_type is None
            or relationship_type.glossary_id != source.glossary_id
            or relationship_type.state != "active"
        ):
            raise HTTPException(
                status_code=422,
                detail="Relationship type is not available in the subject's glossary",
            )
        allow_self = relationship_type.allow_self

    return repository.list_terms(
        db,
        actor,
        None,
        query.strip() if query and query.strip() else None,
        archived,
        offset,
        limit,
        exclude_term_id=None if allow_self else source.id,
        glossary_ids=external_glossary_ids | {source_glossary.id},
    )


def read_business_term(term_id: int, db: Session, current_user: User) -> BusinessTerm:
    business_term = readable_term(db, term_id, current_user)
    record_marketplace_view("business_term", business_term.id, current_user, db)
    return business_term
