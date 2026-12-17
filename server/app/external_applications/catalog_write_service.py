"""Explicit application grants author Glossaries, edit Term drafts and publish exact content."""

from typing import overload

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit.service import set_audit_actor
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    require_contribution,
    require_resource_contribution,
)
from app.authorization.principal import AgentPrincipal, ApplicationPrincipal
from app.business_terms import repository as term_repository
from app.business_terms import service as terms
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import (
    BusinessTermCreate,
    TermProperty,
    WorkingRevisionWrite,
)
from app.external_agents.service import current_agent
from app.external_applications.catalog_schemas import (
    AgentDraftTermRead,
    ApplicationDraftTermCreate,
    ApplicationDraftTermRead,
    ApplicationGlossary,
    ApplicationGlossaryCreate,
    ApplicationGlossaryEdit,
    ApplicationTermEdit,
    ApplicationTermWorkspace,
    DraftTermCreationRead,
)
from app.external_applications.catalog_service import glossary_query
from app.external_applications.service import current_application
from app.glossaries import service as glossaries
from app.glossaries.model import Glossary
from app.glossaries.schemas import GlossaryWrite


def require_writer(
    db: Session,
    actor: ApplicationPrincipal | AgentPrincipal,
    permission: str,
    *,
    agent_permission: str,
) -> ApplicationPrincipal | AgentPrincipal:
    # Lock live registration and credential authority through the committed catalogue change.
    if isinstance(actor, AgentPrincipal):
        # Explicit integration grants replace human domain-role authority, with the same catalogue scope.
        return current_agent(
            db, actor, {"glossary_get_context", agent_permission}, lock=True
        )
    if not isinstance(actor, ApplicationPrincipal):
        raise HTTPException(403, "Use an external application bearer token")
    return current_application(
        db,
        actor.application_id,
        actor.credential_id,
        actor.domain_id,
        {"glossary_read", permission},
        lock=True,
    )


def save_glossary(
    db: Session, glossary: Glossary, actor: ApplicationPrincipal | AgentPrincipal
) -> ApplicationGlossary:
    # Capture the same public projection as reads, then commit shared indexing and audit work atomically.
    try:
        db.flush()
        row = (
            db.execute(glossary_query(actor, "").where(Glossary.id == glossary.id))
            .mappings()
            .one()
        )
        result = ApplicationGlossary.model_validate(row)
        glossaries.commit_glossary(glossary, db)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Glossary could not be saved") from None
    except Exception:
        # Failed indexing or audit work cannot leave a pending catalogue mutation in a reused session.
        db.rollback()
        raise
    return result


def create_glossary(
    data: ApplicationGlossaryCreate,
    db: Session,
    actor: ApplicationPrincipal | AgentPrincipal,
) -> ApplicationGlossary:
    # The integration chooses a human owner, while domain, public visibility and ordinary Glossary kind stay fixed.
    actor = require_writer(
        db, actor, "glossary_write", agent_permission="glossary_create"
    )
    canonical = GlossaryWrite(
        **data.model_dump(),
        domain_id=actor.domain_id,
        status="public",
        is_collection=False,
    )
    glossaries.validate_glossary_identity_references(canonical, db)
    # Application grants cannot override a paused Glossary experience in this domain or across Marketplace.
    require_contribution(
        db,
        actor,
        authorized=True,
        action=CA.CREATE,
        scopes=[ContributionScope(CS.GLOSSARY, actor.domain_id)],
    )
    set_audit_actor(db, actor)
    glossary = Glossary(**canonical.model_dump())
    db.add(glossary)
    return save_glossary(db, glossary, actor)


def edit_glossary(
    glossary_id: int,
    data: ApplicationGlossaryEdit,
    db: Session,
    actor: ApplicationPrincipal | AgentPrincipal,
) -> ApplicationGlossary:
    # Lock and recheck visibility so a concurrent privacy/domain move cannot authorize a stale write.
    actor = require_writer(
        db, actor, "glossary_write", agent_permission="glossary_update"
    )
    glossary = term_repository.lock_glossary(db, glossary_id)
    if (
        glossary is None
        or glossary.domain_id != actor.domain_id
        or glossary.status != "public"
        or glossary.is_collection
    ):
        raise HTTPException(404, "Glossary not found")
    require_resource_contribution(db, actor, glossary)
    set_audit_actor(db, actor)
    glossary.name = data.name
    glossary.description = data.description
    return save_glossary(db, glossary, actor)


@overload
def create_draft_term(
    data: ApplicationDraftTermCreate, db: Session, actor: ApplicationPrincipal
) -> ApplicationDraftTermRead:
    # Existing application callers retain their exact creation receipt type.
    ...


@overload
def create_draft_term(
    data: ApplicationDraftTermCreate, db: Session, actor: AgentPrincipal
) -> AgentDraftTermRead:
    # Agent receipts identify their own author rather than impersonating an application.
    ...


def create_draft_term(
    data: ApplicationDraftTermCreate,
    db: Session,
    actor: ApplicationPrincipal | AgentPrincipal,
) -> ApplicationDraftTermRead | AgentDraftTermRead:
    # Creating a Term never enables publication or exposes unrelated drafts through application discovery.
    actor = require_writer(
        db,
        actor,
        "business_term_create_draft",
        agent_permission="business_term_create_draft",
    )
    glossary = term_repository.lock_glossary(db, data.glossary_id)
    if (
        glossary is None
        or glossary.domain_id != actor.domain_id
        or glossary.status != "public"
        or glossary.is_collection
    ):
        raise HTTPException(404, "Glossary not found")
    canonical = BusinessTermCreate(**data.model_dump())
    terms.validate_owner_reference(db, canonical.business_term_owner_id)
    # Draft authoring obeys the same contribution switches as human Term creation.
    require_contribution(
        db,
        actor,
        authorized=True,
        action=CA.CREATE,
        scopes=[ContributionScope(CS.BUSINESS_TERM, actor.domain_id)],
    )
    set_audit_actor(db, actor)
    try:
        # The ordinary constructor writes a stable identity, immutable draft revision and its properties.
        term = terms.stage_draft_term(db, canonical, actor)
        assert term.working_revision_id is not None
        receipt = DraftTermCreationRead(
            id=term.id,
            glossary_id=glossary.id,
            domain_id=actor.domain_id,
            name=term.name,
            definition=term.definition,
            business_term_owner_id=term.business_term_owner_id,
            status="draft",
            version=term.version,
            working_revision_id=term.working_revision_id,
            properties=data.properties,
        )
        # Revision authorship and the response use the same independent integration identity.
        result = (
            AgentDraftTermRead(**receipt.model_dump(), creator_agent_id=actor.agent_id)
            if isinstance(actor, AgentPrincipal)
            else ApplicationDraftTermRead(
                **receipt.model_dump(), creator_application_id=actor.application_id
            )
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Business term could not be saved") from None
    except Exception:
        # A partial identity/revision pair must be discarded even when an unexpected collaborator fails.
        db.rollback()
        raise
    return result


def term_authority(
    db: Session, actor: ApplicationPrincipal | AgentPrincipal, permission: str
) -> ApplicationPrincipal | AgentPrincipal:
    # Independent editing and publication grants share explicit draft-read prerequisites and live credential checks.
    if isinstance(actor, AgentPrincipal):
        # A draft workspace is deliberately granted separately from existing metadata reads.
        mapped = {
            "business_term_read_draft": "business_term_get_workspace",
            "business_term_write": "business_term_update",
            "glossary_publish": "business_term_publish",
        }[permission]
        return current_agent(
            db,
            actor,
            {"glossary_get_context", "business_term_get_workspace", mapped},
            lock=True,
        )
    if not isinstance(actor, ApplicationPrincipal):
        raise HTTPException(403, "Use an external application bearer token")
    return current_application(
        db,
        actor.application_id,
        actor.credential_id,
        actor.domain_id,
        {"glossary_read", "business_term_read_draft", permission},
        lock=True,
    )


def locked_native_term(
    db: Session, term_id: int, actor: ApplicationPrincipal | AgentPrincipal
) -> BusinessTerm:
    # Match human lock ordering and refresh scope under both container and Term locks.
    initial = db.get(BusinessTerm, term_id)
    if initial is None:
        raise HTTPException(404, "Business term not found")
    glossary = term_repository.lock_glossary(db, initial.glossary_id)
    term = term_repository.lock_term(db, term_id)
    if (
        glossary is None
        or glossary.domain_id != actor.domain_id
        or glossary.status != "public"
        or glossary.is_collection
        or term is None
        or term.glossary_id != glossary.id
        or term.kind != "business_term"
        or term.is_imported
        or not term.current
    ):
        raise HTTPException(404, "Business term not found")
    terms.require_active(term)
    if term.working_revision_id is not None:
        revision = term_repository.get_revision(db, term.id, term.working_revision_id)
        if (
            revision is None
            or revision.kind != "business_term"
            or revision.is_context_only
        ):
            raise HTTPException(409, "Draft is not native Business Term content")
    return term


def term_workspace(
    db: Session, term: BusinessTerm, actor: ApplicationPrincipal | AgentPrincipal
) -> ApplicationTermWorkspace:
    # Draft access is confined to this authoring projection; published discovery remains unchanged.
    revision_id = term.working_revision_id or term.published_revision_id
    revision = (
        term_repository.get_revision(db, term.id, revision_id) if revision_id else None
    )
    if revision is None:
        raise HTTPException(409, "Business term has no content revision")
    return ApplicationTermWorkspace(
        id=term.id,
        glossary_id=term.glossary_id,
        domain_id=actor.domain_id,
        business_term_owner_id=term.business_term_owner_id,
        row_version=term.row_version,
        working_revision_id=term.working_revision_id,
        published_revision_id=term.published_revision_id,
        revision_id=revision.id,
        version=revision.revision_number,
        status="draft" if term.working_revision_id is not None else "published",
        name=revision.name,
        definition=revision.definition,
        change_reason=revision.change_reason,
        properties=[
            TermProperty(name=prop.name, value=prop.value)
            for prop in term_repository.get_properties(db, revision.id)
        ],
    )


def read_term_workspace(
    term_id: int, db: Session, actor: ApplicationPrincipal | AgentPrincipal
) -> ApplicationTermWorkspace:
    # A separate read grant deliberately exposes drafts without expanding published-only searches.
    actor = term_authority(db, actor, "business_term_read_draft")
    return term_workspace(db, locked_native_term(db, term_id, actor), actor)


def change_term_content(
    term_id: int,
    data: ApplicationTermEdit | int,
    if_match: str | None,
    db: Session,
    actor: ApplicationPrincipal | AgentPrincipal,
) -> ApplicationTermWorkspace:
    # An edit stages content; an exact revision ID publishes it under a separately checked grant.
    publication = isinstance(data, int)
    actor = term_authority(
        db, actor, "glossary_publish" if publication else "business_term_write"
    )
    term = locked_native_term(db, term_id, actor)
    terms.check_version(term, terms.parse_if_match(if_match))
    set_audit_actor(db, actor)
    try:
        if isinstance(data, int):
            revision = term_repository.get_revision(db, term.id, data)
            if revision is None or data != term.working_revision_id:
                raise HTTPException(
                    409, "Revision is not the current working draft of this term"
                )
            terms.publish_content_revision(db, term, revision, actor)
        else:
            require_resource_contribution(db, actor, term)
            terms.stage_working_content(
                db, term, WorkingRevisionWrite(**data.model_dump()), actor
            )
        result = term_workspace(db, term, actor)
        db.commit()
        return result
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Business term could not be saved") from None
    except Exception:
        # A failed publication, index refresh or audit write cannot leave partial revisions or pointers.
        db.rollback()
        raise
