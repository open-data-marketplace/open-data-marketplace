"""Shared contribution decisions and transaction fences for catalogue and background writes."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.authorization.contribution_catalogue import (
    CONTRIBUTION_RULES,
    ContributionAction,
    ContributionGroup,
    ContributionSubject,
)
from app.authorization.principal import PublicationPrincipal
from app.business_rules.model import BusinessRule
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.business_values.model import BusinessValue
from app.critical_data_elements.model import CriticalDataElement
from app.data_issues.model import DataIssue
from app.data_products.model import DataProduct
from app.data_quality.model import DataQualityCheck
from app.data_use_contracts.models import DataUseContract, DataUseContractDataProduct
from app.domains.feature_scope import DomainFeatureScope, application_scope
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.logical_data_models.model import LogicalDataModel
from app.source_systems.model import SourceSystem
from app.use_cases.model import UseCase
from app.users.model import User

S = ContributionSubject
A = ContributionAction


@dataclass(frozen=True)
class ContributionScope:
    # Scopes come from persisted ownership or a validated destination, never the viewer's filter.
    subject: ContributionSubject
    domain_id: int | None

    def __post_init__(self) -> None:
        # Null is meaningful only for existing enterprise/shared or Application-only subjects.
        if self.domain_id is None:
            if not CONTRIBUTION_RULES[self.subject].allows_without_data_domain:
                raise ValueError(
                    "This contribution requires an accountable Data Domain"
                )
        elif isinstance(self.domain_id, bool) or self.domain_id <= 0:
            raise ValueError("A Data Domain identifier must be positive")


class ContributionDenial(BaseModel):
    # The same stable explanation can populate a capability response or a sanitized HTTP 403.
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: Literal[
        "PERMISSION_REQUIRED",
        "DOMAIN_CONTRIBUTION_DISABLED",
        "DOMAIN_SCOPE_UNAVAILABLE",
    ]
    message: str
    action: ContributionAction
    group: ContributionGroup | None = None
    domain_id: int | None = None


class ContributionDecision(BaseModel):
    # An allowed decision does not add authority: the caller must supply its existing authorization result.
    model_config = ConfigDict(extra="forbid", frozen=True)

    allowed: bool
    denial: ContributionDenial | None = None


def domain_contribution_denial(
    action: ContributionAction,
    group: ContributionGroup,
    domain_id: int,
    enabled: bool | None,
) -> ContributionDenial | None:
    # An absent Domain differs from an existing Domain with the default enabled setting.
    if enabled is None:
        return ContributionDenial(
            code="DOMAIN_SCOPE_UNAVAILABLE",
            message="The accountable Data Domain is unavailable.",
            action=action,
            group=group,
            domain_id=domain_id,
        )
    if not enabled:
        return ContributionDenial(
            code="DOMAIN_CONTRIBUTION_DISABLED",
            message="Contributions to this group are disabled for the accountable Data Domain. Existing content remains readable under your normal permissions.",
            action=action,
            group=group,
            domain_id=domain_id,
        )
    return None


ScopedResource = (
    DataProduct
    | UseCase
    | BusinessValue
    | DataUseContract
    | DataUseContractDataProduct
    | Glossary
    | BusinessTerm
    | Asset
    | LogicalDataModel
    | DataQualityCheck
    | DataIssue
    | BusinessRule
    | CriticalDataElement
)
TERM_SUBJECTS: dict[str, ContributionSubject] = {
    "business_term": S.BUSINESS_TERM,
    "business_object": S.BUSINESS_OBJECT,
    "business_attribute": S.BUSINESS_ATTRIBUTE,
}


def _parent[Resource](
    db: Session, model: type[Resource], identity: int, *, fresh: bool = False
) -> Resource:
    # A missing parent is unavailable ownership, not an enterprise/default-enabled scope.
    row = (
        db.get(model, identity, populate_existing=True)
        if fresh
        else db.get(model, identity)
    )
    if row is None:
        raise HTTPException(404, "Contribution context is unavailable")
    return row


def term_destination_scope(
    db: Session,
    glossary_id: int,
    kind: Literal["business_term", "business_object", "business_attribute"],
    *,
    fresh: bool = False,
) -> ContributionScope:
    # Creation and kind changes use the selected Glossary's actual domain and proposed business kind.
    glossary = _parent(db, Glossary, glossary_id, fresh=fresh)
    return ContributionScope(TERM_SUBJECTS[kind], glossary.domain_id)


def resource_contribution_scope(
    db: Session, resource: ScopedResource, *, fresh: bool = False
) -> ContributionScope:
    # Resolve accountability from a service-loaded record, following parent ownership where needed.
    if isinstance(resource, DataProduct):
        return ContributionScope(S.DATA_PRODUCT, resource.domain_id)
    if isinstance(resource, UseCase):
        return ContributionScope(S.USE_CASE, resource.domain_id)
    if isinstance(resource, BusinessValue | DataUseContract):
        parent = _parent(db, UseCase, resource.use_case_id, fresh=fresh)
        subject = (
            S.BUSINESS_VALUE
            if isinstance(resource, BusinessValue)
            else S.DATA_USE_CONTRACT
        )
        return ContributionScope(subject, parent.domain_id)
    if isinstance(resource, DataUseContractDataProduct):
        # Supplier decisions belong to the Product's domain, independently of the consumer's domain.
        product = _parent(db, DataProduct, resource.data_product_id, fresh=fresh)
        return ContributionScope(S.CONTRACT_APPROVAL, product.domain_id)
    if isinstance(resource, Glossary):
        return ContributionScope(
            S.COLLECTION if resource.is_collection else S.GLOSSARY, resource.domain_id
        )
    if isinstance(resource, BusinessTerm):
        return term_destination_scope(
            db, resource.glossary_id, resource.kind, fresh=fresh
        )
    if isinstance(resource, Asset):
        # This includes explicit overrides and stored catalog resolution; Source defaults alone are insufficient.
        source = None
        if (
            fresh
            and resource.source_system_id is not None
            and resource.data_domain_id is None
            and resource.assignment_resolved_at is None
            and resource.assignment_mode == "inherited"
        ):
            source = _parent(db, SourceSystem, resource.source_system_id, fresh=True)
        return ContributionScope(S.DATA_ASSET, resource.resolve_domain_id(source))
    if isinstance(resource, LogicalDataModel):
        return ContributionScope(S.LOGICAL_DATA_MODEL, resource.data_domain_id)
    if isinstance(resource, DataQualityCheck):
        asset = _parent(db, Asset, resource.asset_id, fresh=fresh)
        return ContributionScope(
            S.DATA_QUALITY_CHECK,
            resource_contribution_scope(db, asset, fresh=fresh).domain_id,
        )
    if isinstance(resource, DataIssue):
        return ContributionScope(S.DATA_ISSUE, resource.data_domain_id)
    if isinstance(resource, BusinessRule):
        return ContributionScope(S.BUSINESS_RULE, resource.data_domain_id)
    if isinstance(resource, CriticalDataElement):
        # A designation's own scope controls it, not the referenced Term's domain.
        return ContributionScope(S.CRITICAL_DATA_ELEMENT, resource.data_domain_id)
    raise TypeError("Unsupported contribution resource")


def require_resource_contribution(
    db: Session,
    actor: PublicationPrincipal,
    resource: ScopedResource,
    action: ContributionAction = A.EDIT,
    *,
    destination: ContributionScope | None = None,
) -> None:
    # Call after existing authority checks; preserve both accountable scopes until the caller commits.
    scopes = (
        resource_transition_scopes(db, resource, destination, fresh=True)
        if destination is not None
        else (resource_contribution_scope(db, resource, fresh=True),)
    )
    require_contribution(db, actor, authorized=True, action=action, scopes=scopes)


def glossary_content_transition_scopes(
    db: Session, glossary: Glossary, destination_domain_id: int
) -> tuple[ContributionScope, ...]:
    # A container move transfers its concepts and shared working content, independently of the container's own group.
    if destination_domain_id == glossary.domain_id:
        return ()
    kinds = set(
        db.scalars(
            select(BusinessTerm.kind).where(BusinessTerm.glossary_id == glossary.id)
        )
    )
    kinds.update(
        db.scalars(
            select(BusinessTermRevision.kind)
            .join(
                BusinessTerm,
                BusinessTerm.working_revision_id == BusinessTermRevision.id,
            )
            .where(BusinessTerm.glossary_id == glossary.id)
        )
    )
    return tuple(
        ContributionScope(TERM_SUBJECTS[kind], domain)
        for kind in sorted(kinds)
        for domain in (glossary.domain_id, destination_domain_id)
    )


def term_asset_mapping_scope(
    db: Session, term: BusinessTerm, *, fresh: bool = False
) -> ContributionScope:
    # Legacy physical mapping endpoints accept every Term kind; Objects and Attributes still belong to modelling.
    scope = resource_contribution_scope(db, term, fresh=fresh)
    subjects = {
        S.BUSINESS_TERM: S.TERM_ASSET_MAPPING,
        S.BUSINESS_OBJECT: S.BUSINESS_OBJECT_ASSET_MAPPING,
        S.BUSINESS_ATTRIBUTE: S.BUSINESS_ATTRIBUTE_ASSET_MAPPING,
    }
    return ContributionScope(subjects[scope.subject], scope.domain_id)


def resource_transition_scopes(
    db: Session,
    resource: ScopedResource,
    destination: ContributionScope,
    *,
    fresh: bool = False,
) -> tuple[ContributionScope, ...]:
    # Capture the persisted source before applying a move or kind change, so neither side can bypass its group.
    current = resource_contribution_scope(db, resource, fresh=fresh)
    return (current,) if current == destination else (current, destination)


def contribution_decision(
    db: Session,
    actor: PublicationPrincipal | None,
    *,
    authorized: bool,
    action: ContributionAction,
    scopes: Sequence[ContributionScope],
    lock: bool = False,
    private_draft: bool = False,
) -> ContributionDecision:
    # Existing authorization is checked first so a scope restriction never grants rights or leaks configuration.
    if not authorized or (isinstance(actor, User) and actor.is_disabled):
        return ContributionDecision(
            allowed=False,
            denial=ContributionDenial(
                code="PERMISSION_REQUIRED",
                message="You do not have permission to perform this action.",
                action=action,
            ),
        )
    if not scopes:
        raise ValueError("A contribution decision requires its accountable scopes")
    for scope in scopes:
        rule = CONTRIBUTION_RULES[scope.subject]
        if action not in rule.writes | rule.safe_stops | {A.READ, A.VALIDATE}:
            raise ValueError(
                f"Unsupported {action.value} action for {scope.subject.value}"
            )
    # Reads, pure diagnostics and named safe stops keep existing rights; discard needs independently verified privacy/ownership.
    constrained = [
        scope
        for scope in scopes
        if action in CONTRIBUTION_RULES[scope.subject].writes
        or (action == A.DISCARD_DRAFT and not private_draft)
    ]
    if constrained:
        # Application switches override every accountable domain, including shared catalogues.
        with db.no_autoflush:
            active = application_scope(db, lock=lock)
        for scope in constrained:
            group = CONTRIBUTION_RULES[scope.subject].group
            if getattr(active, f"{group.value}_enabled", None) is False:
                return ContributionDecision(
                    allowed=False,
                    denial=ContributionDenial(
                        code="DOMAIN_CONTRIBUTION_DISABLED",
                        message="This experience is disabled application-wide.",
                        action=action,
                        group=group,
                        domain_id=scope.domain_id,
                    ),
                )
    domain_ids = sorted(
        {scope.domain_id for scope in constrained if scope.domain_id is not None}
    )
    configurations: dict[int, dict[ContributionGroup, bool]] = {}
    if domain_ids:
        # Read scalar columns freshly rather than trusting an earlier ORM identity-map snapshot.
        columns = [
            getattr(DomainFeatureScope, f"{group.value}_enabled")
            for group in ContributionGroup
        ]
        statement = (
            select(Domain.id, *columns)
            .outerjoin(
                DomainFeatureScope,
                DomainFeatureScope.domain_id == Domain.id,
            )
            .where(Domain.id.in_(domain_ids))
            .order_by(Domain.id)
        )
        with db.no_autoflush:
            if lock:
                # Acquire locks first: a concurrent settings save may commit while this query waits.
                list(
                    db.scalars(
                        select(Domain.id)
                        .where(Domain.id.in_(domain_ids))
                        .order_by(Domain.id)
                        .with_for_update()
                    )
                )
            # A separate statement gets a fresh PostgreSQL snapshot after any settings writer releases its lock.
            for row in db.execute(statement).mappings():
                configurations[row["id"]] = {
                    group: row[f"{group.value}_enabled"] is not False
                    for group in ContributionGroup
                }
    for scope in constrained:
        if scope.domain_id is None:
            continue
        group = CONTRIBUTION_RULES[scope.subject].group
        values = configurations.get(scope.domain_id)
        denial = domain_contribution_denial(
            action, group, scope.domain_id, values[group] if values else None
        )
        if denial is not None:
            return ContributionDecision(allowed=False, denial=denial)
    return ContributionDecision(allowed=True)


def require_background_contribution(
    db: Session, action: ContributionAction, scopes: Sequence[ContributionScope]
) -> None:
    # Trusted worker coordinators retain their existing lease/authorization fencing; every committed catalogue effect also needs current group availability.
    require_contribution(db, None, authorized=True, action=action, scopes=scopes)


def require_contribution(
    db: Session,
    actor: PublicationPrincipal | None,
    *,
    authorized: bool,
    action: ContributionAction,
    scopes: Sequence[ContributionScope],
    private_draft: bool = False,
) -> None:
    # Write services call this inside their transaction and retain the locks through their own commit/rollback.
    decision = contribution_decision(
        db,
        actor,
        authorized=authorized,
        action=action,
        scopes=scopes,
        lock=True,
        private_draft=private_draft,
    )
    if decision.denial is not None:
        raise HTTPException(
            403, decision.denial.model_dump(mode="json", exclude_none=True)
        )
