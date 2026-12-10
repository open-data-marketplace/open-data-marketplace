"""Application rules for glossary hierarchy, visibility and safe deletion.

Public glossaries and their draft terms are readable by every signed-in person.
Private glossaries require ownership, exact-domain governance responsibility or
administration rights. Maintenance and independent-agent grants remain separate.
"""

from typing import Literal

from fastapi import (
    HTTPException,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import app.relationships.repository as relationship_repository
from app.activity.service import record_marketplace_view
from app.audit.service import set_audit_actor
from app.authorization import policy
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    glossary_content_transition_scopes,
    require_contribution,
    require_resource_contribution,
)
from app.authorization.principal import AgentPrincipal, Principal
from app.business_terms.schemas import BusinessTermKind, BusinessTermResponse
from app.core.database.transactions import commit_deletion
from app.domains.model import Domain
from app.glossaries import repository
from app.glossaries.model import Glossary
from app.glossaries.schemas import (
    GlossaryAncestorsResponse,
    GlossaryBreadcrumbResponse,
    GlossaryTermPageResponse,
    GlossaryWrite,
    RelationshipTargetGlossaryResponse,
)
from app.semantic_index.indexing import catalogue
from app.tags.assignment_repository import delete_for_entities
from app.tags.filtering import TagFilter
from app.users.model import User

MAX_ANCESTOR_DEPTH = 100


def can_read(db: Session, glossary: Glossary, user: Principal) -> bool:
    # Publication state never hides terms in public glossaries from signed-in people.
    if isinstance(user, AgentPrincipal):
        return glossary.domain_id == user.domain_id and glossary.status == "public"
    return (
        glossary.status == "public"
        or glossary.glossary_owner_id == user.id
        or policy.has_domain_responsibility(db, user, glossary.domain_id)
    )


def can_manage(db: Session, glossary: Glossary, user: Principal) -> bool:
    return policy.can_manage_glossary(db, glossary, user)


def get_readable_glossary(db: Session, glossary_id: int, user: Principal) -> Glossary:
    # Missing and private glossaries share a response so hidden catalogue records cannot be probed.
    glossary = repository.get_glossary(db, glossary_id)
    if glossary is None or not can_read(db, glossary, user):
        raise HTTPException(status_code=404, detail="Glossary not found")
    return glossary


def require_manage(db: Session, glossary: Glossary, user: User) -> None:
    if not can_manage(db, glossary, user):
        raise HTTPException(status_code=403, detail="You cannot manage this glossary")


def readable_ancestors(
    db: Session, glossary: Glossary, user: Principal
) -> tuple[list[Glossary], bool]:
    """Return root-first ancestors the user may read, and whether the chain was cut.

    The walk stops at the first unreadable ancestor so hidden names are not leaked.
    """
    chain: list[Glossary] = []
    seen = {glossary.id}
    parent_id = glossary.glossary_parent_id
    truncated = False
    while parent_id is not None and parent_id not in seen:
        if len(chain) >= MAX_ANCESTOR_DEPTH:
            truncated = True
            break
        parent = repository.get_glossary(db, parent_id)
        if parent is None:
            break
        if not can_read(db, parent, user):
            truncated = True
            break
        chain.append(parent)
        seen.add(parent.id)
        parent_id = parent.glossary_parent_id
    chain.reverse()
    return chain, truncated


def validate_parent(
    db: Session,
    parent_id: int | None,
    user: User,
    glossary: Glossary | None = None,
    hierarchy: dict[int, Glossary] | None = None,
) -> None:
    """Validate a proposed parent for a new glossary or a reparenting of `glossary`."""
    if parent_id is None:
        return
    if glossary is not None and parent_id == glossary.id:
        raise HTTPException(
            status_code=422, detail="A glossary cannot be its own parent"
        )

    parent = (
        hierarchy.get(parent_id)
        if hierarchy is not None
        else repository.get_glossary(db, parent_id, lock=glossary is not None)
    )
    if parent is None or not can_read(db, parent, user):
        raise HTTPException(
            status_code=422, detail="Parent must be an existing glossary"
        )

    unchanged = glossary is not None and glossary.glossary_parent_id == parent_id
    if not unchanged and not can_manage(db, parent, user):
        raise HTTPException(
            status_code=403, detail="You cannot manage the parent glossary"
        )

    if glossary is not None and glossary.id is not None:
        # Walk the locked snapshot when reparenting; creation cannot introduce a cycle.
        seen = {parent.id}
        ancestor_id = parent.glossary_parent_id
        while ancestor_id is not None and ancestor_id not in seen:
            if ancestor_id == glossary.id:
                raise HTTPException(
                    status_code=422,
                    detail="A glossary cannot be moved under one of its descendants",
                )
            seen.add(ancestor_id)
            ancestor = (
                hierarchy.get(ancestor_id)
                if hierarchy is not None
                else repository.get_glossary(db, ancestor_id, lock=True)
            )
            ancestor_id = ancestor.glossary_parent_id if ancestor else None


def require_deletable(db: Session, glossary: Glossary) -> None:
    """Refuse deletion while the glossary still anchors child glossaries or terms."""
    if repository.count_children(db, glossary.id) > 0:
        raise HTTPException(
            status_code=409,
            detail="Glossary has child glossaries; move or delete them first",
        )
    if relationship_repository.count_types(db, glossary.id) > 0:
        raise HTTPException(
            status_code=409,
            detail="Glossary still has relationship types and cannot be deleted",
        )
    if repository.count_terms(db, glossary.id) > 0:
        raise HTTPException(
            status_code=409,
            detail="Glossary still contains business terms and cannot be deleted",
        )


def get_glossary_or_404(
    glossary_id: int, db: Session, current_user: Principal
) -> Glossary:
    return get_readable_glossary(db, glossary_id, current_user)


def require_glossary_access(
    db: Session, glossary: Glossary, current_user: User
) -> None:
    require_manage(db, glossary, current_user)


def validate_glossary_references(
    data: GlossaryWrite,
    db: Session,
    current_user: User,
    glossary: Glossary | None = None,
    hierarchy: dict[int, Glossary] | None = None,
) -> None:
    validate_glossary_identity_references(data, db)
    if glossary is None or "glossary_parent_id" in data.model_fields_set:
        validate_parent(db, data.glossary_parent_id, current_user, glossary, hierarchy)


def validate_glossary_identity_references(data: GlossaryWrite, db: Session) -> None:
    # Accountable domains and human owners must exist for every Glossary creation channel.
    if db.get(Domain, data.domain_id) is None:
        raise HTTPException(status_code=422, detail="Domain must be an existing domain")
    if db.get(User, data.glossary_owner_id) is None:
        raise HTTPException(
            status_code=422, detail="Glossary owner must be an existing user"
        )


def commit_glossary(glossary: Glossary, db: Session) -> Glossary:
    try:
        if catalogue.worker_settings().indexing_enabled:
            db.flush()
            catalogue.glossary_changed(db, glossary.id)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="Glossary could not be saved"
        ) from None
    db.refresh(glossary)
    return glossary


def create_glossary(
    data: GlossaryWrite,
    db: Session,
    current_user: User,
    *,
    commit: bool = True,
) -> Glossary:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    if not policy.can_manage_catalog_domain(db, current_user, data.domain_id):
        raise HTTPException(
            status_code=403, detail="You cannot create a glossary in this domain"
        )
    if not policy.is_admin(current_user) and data.glossary_owner_id != current_user.id:
        raise HTTPException(
            status_code=403, detail="You can only assign yourself as glossary owner"
        )
    hierarchy = (
        repository.lock_glossary_hierarchy(db)
        if data.glossary_parent_id is not None
        else None
    )
    validate_glossary_references(data, db, current_user, hierarchy=hierarchy)
    require_contribution(
        db,
        current_user,
        authorized=True,
        action=CA.CREATE,
        scopes=[
            ContributionScope(
                CS.COLLECTION if data.is_collection else CS.GLOSSARY, data.domain_id
            )
        ],
    )
    glossary = Glossary(**data.model_dump())
    db.add(glossary)
    if commit:
        return commit_glossary(glossary, db)
    db.flush()
    return glossary


def list_glossaries(
    db: Session,
    current_user: User,
    domain_id: int | None = None,
    parent_id: int | None = None,
    roots_only: bool = False,
    offset: int = 0,
    limit: int = 100,
    tag_filter: TagFilter | None = None,
    scope: Literal["terms", "collections", "collection_management"] | None = None,
) -> list[Glossary]:
    return repository.list_glossaries(
        db,
        current_user,
        domain_id=domain_id,
        parent_id=parent_id,
        roots_only=roots_only,
        offset=offset,
        limit=limit,
        tag_filter=tag_filter,
        scope=scope,
    )


def list_relationship_target_glossaries(
    db: Session,
    source_glossary_id: int,
    current_user: Principal,
    query: str | None,
    offset: int,
    limit: int,
    exclude_ids: list[int],
) -> list[RelationshipTargetGlossaryResponse]:
    source = get_readable_glossary(db, source_glossary_id, current_user)
    normalized_query = query.strip() if query and query.strip() else None
    rows = repository.relationship_target_glossaries(
        db,
        current_user,
        source,
        normalized_query,
        offset,
        limit,
        set(exclude_ids) | {source.id},
    )
    return [
        RelationshipTargetGlossaryResponse(
            id=glossary.id,
            name=glossary.name,
            description=glossary.description,
            business_term_count=count,
            is_current_glossary=glossary.id == source.id,
        )
        for glossary, count in rows
    ]


def read_glossary(glossary_id: int, db: Session, current_user: User) -> Glossary:
    glossary = get_glossary_or_404(glossary_id, db, current_user)
    record_marketplace_view("glossary", glossary.id, current_user, db)
    return glossary


def list_glossary_children(
    glossary_id: int,
    db: Session,
    current_user: Principal,
    offset: int = 0,
    limit: int = 100,
) -> list[Glossary]:
    glossary = get_glossary_or_404(glossary_id, db, current_user)
    return repository.list_children(db, current_user, glossary.id, offset, limit)


def list_glossary_ancestors(
    glossary_id: int, db: Session, current_user: Principal
) -> GlossaryAncestorsResponse:
    glossary = get_glossary_or_404(glossary_id, db, current_user)
    ancestors, truncated = readable_ancestors(db, glossary, current_user)
    return GlossaryAncestorsResponse(
        items=[GlossaryBreadcrumbResponse.model_validate(a) for a in ancestors],
        truncated=truncated,
    )


def list_glossary_terms(
    glossary_id: int,
    db: Session,
    current_user: Principal,
    owner_id: int | None = None,
    status: Literal["draft", "published"] | None = None,
    offset: int = 0,
    limit: int = 25,
    kinds: list[BusinessTermKind] | None = None,
) -> GlossaryTermPageResponse:
    glossary = get_glossary_or_404(glossary_id, db, current_user)
    terms, total = repository.list_terms(
        db,
        glossary.id,
        owner_id=owner_id,
        status=status,
        offset=offset,
        limit=limit,
        kinds=kinds,
        actor=current_user,
    )
    return GlossaryTermPageResponse(
        items=[BusinessTermResponse.model_validate(term) for term in terms],
        total=total,
        offset=offset,
        limit=limit,
    )


def update_glossary(
    glossary_id: int, data: GlossaryWrite, db: Session, current_user: User
) -> Glossary:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    glossary = get_glossary_or_404(glossary_id, db, current_user)
    if "glossary_parent_id" not in data.model_fields_set:
        # Domain moves serialize with Term creation and kind changes while hierarchy edits retain their existing lock order.
        locked = db.get(
            Glossary, glossary_id, with_for_update=True, populate_existing=True
        )
        if locked is None:
            raise HTTPException(404, "Glossary not found")
        glossary = locked
    require_manage(db, glossary, current_user)
    hierarchy = None
    if "glossary_parent_id" in data.model_fields_set:
        hierarchy = repository.lock_glossary_hierarchy(db)
        glossary = hierarchy.get(glossary_id)
        if glossary is None or not can_read(db, glossary, current_user):
            raise HTTPException(status_code=404, detail="Glossary not found")
        require_manage(db, glossary, current_user)
    if data.domain_id != glossary.domain_id and not policy.can_manage_catalog_domain(
        db, current_user, data.domain_id
    ):
        raise HTTPException(
            status_code=403, detail="You cannot move this glossary to that domain"
        )
    if (
        not policy.is_admin(current_user)
        and data.glossary_owner_id != glossary.glossary_owner_id
    ):
        raise HTTPException(
            status_code=403, detail="Only admins can transfer glossary ownership"
        )
    validate_glossary_references(data, db, current_user, glossary, hierarchy)
    require_resource_contribution(
        db,
        current_user,
        glossary,
        destination=ContributionScope(
            CS.COLLECTION
            if glossary.is_collection or data.is_collection
            else CS.GLOSSARY,
            data.domain_id,
        ),
    )
    child_scopes = glossary_content_transition_scopes(db, glossary, data.domain_id)
    if child_scopes:
        require_contribution(
            db, current_user, authorized=True, action=CA.EDIT, scopes=child_scopes
        )
    # Collection intent is sticky; an ordinary Glossary editor cannot silently clear it.
    glossary.is_collection = glossary.is_collection or data.is_collection
    glossary.name = data.name
    glossary.description = data.description
    glossary.domain_id = data.domain_id
    glossary.glossary_owner_id = data.glossary_owner_id
    if "status" in data.model_fields_set:
        glossary.status = data.status
    if "glossary_parent_id" in data.model_fields_set:
        glossary.glossary_parent_id = data.glossary_parent_id
    if "allow_incoming_cross_glossary_relationships" in data.model_fields_set:
        glossary.allow_incoming_cross_glossary_relationships = (
            data.allow_incoming_cross_glossary_relationships
        )
    if "allow_outgoing_cross_glossary_relationships" in data.model_fields_set:
        glossary.allow_outgoing_cross_glossary_relationships = (
            data.allow_outgoing_cross_glossary_relationships
        )
    return commit_glossary(glossary, db)


def delete_glossary(glossary_id: int, db: Session, current_user: User) -> None:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    glossary = get_glossary_or_404(glossary_id, db, current_user)
    require_manage(db, glossary, current_user)
    require_resource_contribution(db, current_user, glossary, CA.DELETE)
    require_deletable(db, glossary)
    # Glossary deletion is permitted only when empty; clean its own Tag links atomically.
    delete_for_entities(db, "glossary", [glossary.id])
    db.delete(glossary)
    commit_deletion(db, "Glossary is still referenced and cannot be deleted")
