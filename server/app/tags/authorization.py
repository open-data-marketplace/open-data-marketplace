"""Tag capabilities delegate to Marketplace's existing entity edit policies."""

from typing import Literal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.application_domains.model import ApplicationDomain
from app.assets.access import can_manage_data_asset
from app.assets.model import Asset
from app.authorization import policy
from app.authorization.contribution_capabilities import (
    availability,
)
from app.authorization.contribution_catalogue import (
    ContributionAction,
    ContributionSubject,
)
from app.authorization.contributions import (
    ContributionScope,
    require_contribution,
    resource_contribution_scope,
)
from app.business_terms.models.term import BusinessTerm
from app.critical_data_elements.model import CriticalDataElement
from app.data_products.model import DataProduct
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.source_systems.model import SourceSystem
from app.tags.entity_types import TagEntityType
from app.tags.schemas import TagAuthorizationContext, TagPermissions
from app.tags.targets import TARGET_MODELS, TagTarget, visible_targets
from app.use_cases.model import UseCase
from app.users.domain_responsibility import ROLE_LABELS, UserDomainResponsibility
from app.users.model import User


def require_tag_management(actor: User) -> None:
    # tags.manage is the existing privileged platform administration decision.
    require_enabled_user(actor)
    if not policy.can_manage_tags(actor):
        raise HTTPException(403, "You cannot manage global tags")


def require_enabled_user(actor: User) -> None:
    # Services called outside HTTP must not let suspended or non-human callers bypass authentication.
    if not isinstance(actor, User) or actor.is_disabled or not actor.id:
        raise HTTPException(403, "An enabled Marketplace user is required")


def authorize_tag_assignment(
    db: Session,
    actor: User,
    entity_type: TagEntityType,
    entity_id: int,
    action: Literal["read", "assign", "remove"],
) -> TagTarget:
    # Resolve visibility before write authority so private objects remain indistinguishable from missing ones.
    require_enabled_user(actor)
    try:
        entity_type = TagEntityType(entity_type)
    except ValueError:
        raise HTTPException(422, "Unsupported Tag entity type") from None
    if action not in {"read", "assign", "remove"}:
        raise HTTPException(422, "Unsupported Tag assignment action")
    if (
        db.scalar(
            visible_targets(entity_type, actor).where(
                TARGET_MODELS[entity_type].id == entity_id
            )
        )
        is None
    ):
        raise HTTPException(404, "Entity not found")
    model = TARGET_MODELS[entity_type]
    # Fence the tagged entity itself; optional eager-loaded context cannot be locked by PostgreSQL.
    entity = db.get(
        model,
        entity_id,
        with_for_update={"of": model} if action != "read" else False,
        populate_existing=True,
    )
    if entity is None:
        raise HTTPException(404, "Entity not found")
    if action == "read":
        return entity
    if not can_assign_tags(db, actor, entity):
        raise HTTPException(403, "You cannot assign or remove tags on this entity")
    # Tag assignments follow Catalog foundation at the tagged record's accountable domain.
    scope = resource_contribution_scope(db, entity, fresh=True)
    require_contribution(
        db,
        actor,
        authorized=True,
        action=ContributionAction.RELATIONSHIPS,
        scopes=[ContributionScope(ContributionSubject.TAG_ASSIGNMENT, scope.domain_id)],
    )
    return entity


def can_assign_tags(db: Session, actor: User, entity: TagTarget) -> bool:
    # Assignment follows the tagged record; Assets can also use their effective Data Domain.
    if isinstance(entity, CriticalDataElement):
        # Asset custody never grants CDE editing; reuse lifecycle and exact-domain policy.
        from app.critical_data_elements.service import permissions

        return permissions(db, actor, entity.id).edit
    if isinstance(entity, Asset):
        return can_manage_data_asset(db, actor, entity) or (
            entity.effective_domain_id is not None
            and policy.can_manage_catalog_domain(db, actor, entity.effective_domain_id)
        )
    if isinstance(entity, BusinessTerm):
        # Archived definitions must be restored before their metadata can be changed, including Tags.
        return not entity.archived and policy.can_manage_business_term(
            db, entity, actor
        )
    if isinstance(entity, Glossary):
        return policy.can_manage_glossary(db, entity, actor)
    if isinstance(entity, DataProduct):
        return policy.can_manage_data_product(db, entity, actor)
    if isinstance(entity, UseCase):
        return policy.can_manage_use_case(db, entity, actor)
    return False


def assignment_permissions(
    db: Session, actor: User, entity_type: TagEntityType, entity_id: int
) -> TagPermissions:
    # Read authority is checked first, even when the caller only asks whether editing is allowed.
    entity = authorize_tag_assignment(db, actor, entity_type, entity_id, "read")
    allowed = can_assign_tags(db, actor, entity)
    if allowed:
        # Tag assignment is a Catalog foundation action, independent of global Tag administration.
        scope = resource_contribution_scope(db, entity)
        allowed = availability(
            db, actor, ContributionSubject.TAG_ASSIGNMENT, scope.domain_id
        ).allowed
    contexts: list[TagAuthorizationContext] = []
    if not allowed:
        return TagPermissions(can_assign=False, contexts=[])
    if policy.is_admin(actor):
        contexts.append(
            TagAuthorizationContext(
                label="Administrator", scope_type="platform", scope_name="Marketplace"
            )
        )
    else:
        # Scope names describe the actual target; inherited custody is resolved by the existing Asset policy.
        domain_id: int | None = None
        if isinstance(entity, Asset):
            source = (
                db.get(SourceSystem, entity.source_system_id)
                if entity.source_system_id
                else None
            )
            if source is not None:
                domain_id = entity.effective_domain_id
                if (
                    can_manage_data_asset(db, actor, entity)
                    and source.application_domain_id is not None
                ):
                    application = db.get(
                        ApplicationDomain, source.application_domain_id
                    )
                    if application is not None:
                        contexts.append(
                            TagAuthorizationContext(
                                label="Data Custodian",
                                scope_type="application_domain",
                                scope_id=application.id,
                                scope_name=application.name,
                            )
                        )
        elif isinstance(entity, CriticalDataElement):
            domain_id = entity.data_domain_id
        elif isinstance(entity, BusinessTerm):
            glossary = db.get(Glossary, entity.glossary_id)
            domain_id = glossary.domain_id if glossary is not None else None
        else:
            domain_id = entity.domain_id
        if domain_id is not None and (
            policy.can_manage_catalog_domain(db, actor, domain_id)
            or isinstance(entity, UseCase)
        ):
            domain = db.get(Domain, domain_id)
            if domain is not None:
                roles = list(
                    db.scalars(
                        select(UserDomainResponsibility.role).where(
                            UserDomainResponsibility.user_id == actor.id,
                            UserDomainResponsibility.domain_id == domain_id,
                        )
                    )
                )
                label = ", ".join(ROLE_LABELS[role] for role in roles) or (
                    "Functional Owner"
                    if isinstance(entity, UseCase)
                    and domain.functional_owner_id == actor.id
                    else "Data Domain Owner"
                )
                contexts.append(
                    TagAuthorizationContext(
                        label=label,
                        scope_type="data_domain",
                        scope_id=domain.id,
                        scope_name=domain.name,
                    )
                )
    return TagPermissions(can_assign=True, contexts=contexts)
