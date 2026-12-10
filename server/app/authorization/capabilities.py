"""Compute client-facing capabilities using the authoritative policy rules."""

from typing import TypeVar

from fastapi import HTTPException
from sqlalchemy import literal, select
from sqlalchemy.orm import Session

from app.application_domains.scope import owner_domain_ids
from app.assets.access import (
    can_manage_data_asset,
    can_manage_source_assets,
    writable_source_ids,
)
from app.assets.model import Asset
from app.authorization import policy
from app.authorization.contribution_capabilities import (
    availability,
    availability_action,
    contributing_domains,
)
from app.authorization.contribution_catalogue import (
    CONTRIBUTION_RULES,
    ContributionAction,
    ContributionSubject,
)
from app.authorization.contributions import (
    ContributionDenial,
    ContributionScope,
    contribution_decision,
    domain_contribution_denial,
    glossary_content_transition_scopes,
    resource_contribution_scope,
    term_destination_scope,
)
from app.authorization.domain_scope import responsibility_in_domain
from app.authorization.schemas import (
    EffectiveCapabilities,
    EffectiveCapabilitiesPage,
    EffectiveCapabilityItem,
    ResourceType,
)
from app.business_rules.model import BusinessRule
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.business_terms.service import readable_term
from app.critical_data_elements.model import CriticalDataElement
from app.data_issues.model import DataIssue
from app.data_products.model import DataProduct
from app.data_use_contracts.models import DataUseContract, DataUseContractDataProduct
from app.data_use_contracts.service import read_data_use_contract
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.glossaries.service import get_readable_glossary
from app.logical_data_models.model import (
    LogicalAttribute,
    LogicalAttributeAssetMapping,
    LogicalDataModel,
    LogicalEntity,
    LogicalEntityAssetMapping,
)
from app.source_systems.access import (
    can_create_source_system,
    can_manage_source_system,
    can_operate_source_system,
)
from app.source_systems.model import MANUAL_SOURCE_TYPE, SourceSystem
from app.use_cases.model import UseCase
from app.users.model import User

# Capability projections mask contributions without changing the existing read-visibility rules.
ALIASES: dict[ResourceType, ResourceType] = {
    "business_object": "business_term",
    "business_attribute": "business_term",
    "collection": "glossary",
}

SUBJECTS: dict[str, ContributionSubject] = {
    "business_object": ContributionSubject.BUSINESS_OBJECT,
    "business_attribute": ContributionSubject.BUSINESS_ATTRIBUTE,
    "collection": ContributionSubject.COLLECTION,
    "data_product": ContributionSubject.DATA_PRODUCT,
    "use_case": ContributionSubject.USE_CASE,
    "glossary": ContributionSubject.GLOSSARY,
    "business_term": ContributionSubject.BUSINESS_TERM,
    "data_asset": ContributionSubject.DATA_ASSET,
    "logical_data_model": ContributionSubject.LOGICAL_DATA_MODEL,
    "business_rule": ContributionSubject.BUSINESS_RULE,
    "data_issue": ContributionSubject.DATA_ISSUE,
    "critical_data_element": ContributionSubject.CRITICAL_DATA_ELEMENT,
}


def effective_capabilities(
    db: Session,
    actor: User,
    resource_type: ResourceType,
    *,
    resource_id: int | None = None,
    domain_id: int | None = None,
    glossary_id: int | None = None,
    data_product_id: int | None = None,
    source_system_id: int | None = None,
) -> EffectiveCapabilities:
    # First establish ordinary rights; configured availability can only reduce those rights.
    subject = SUBJECTS.get(resource_type)
    if resource_type in {
        "logical_data_model",
        "business_rule",
        "data_issue",
        "critical_data_element",
    }:
        result = _special_capabilities(db, actor, resource_type, resource_id, domain_id)
    else:
        result = _permission_capabilities(
            db,
            actor,
            ALIASES.get(resource_type, resource_type),
            resource_id=resource_id,
            domain_id=domain_id,
            glossary_id=glossary_id,
            data_product_id=data_product_id,
            source_system_id=source_system_id,
        )
    result.resource_type = resource_type
    # Existing governance read access to proposal history survives an authoring restriction.
    result.read_contribution_history = (
        resource_type in {"glossary", "collection", "logical_data_model"}
        and result.manage_relationships
    )
    if subject is None:
        return result
    scope = None
    if resource_id is not None:
        models = {
            "business_object": BusinessTerm,
            "business_attribute": BusinessTerm,
            "collection": Glossary,
            "data_product": DataProduct,
            "use_case": UseCase,
            "glossary": Glossary,
            "business_term": BusinessTerm,
            "data_asset": Asset,
            "logical_data_model": LogicalDataModel,
            "business_rule": BusinessRule,
            "data_issue": DataIssue,
            "critical_data_element": CriticalDataElement,
        }
        row = db.get(models[resource_type], resource_id)
        if row is not None:
            scope = resource_contribution_scope(db, row)
    elif resource_type == "data_asset" and source_system_id is not None:
        source = db.get(SourceSystem, source_system_id)
        if source is None:
            result.create = False
            return result
        # Asset creation belongs to its selected Source's actual default domain, independently of other eligible domains.
        scope = ContributionScope(ContributionSubject.DATA_ASSET, source.data_domain_id)
    elif glossary_id is not None:
        row = db.get(Glossary, glossary_id)
        if row is not None:
            scope = ContributionScope(subject, row.domain_id)
    elif domain_id is not None:
        scope = ContributionScope(subject, domain_id)
    if scope is not None:
        # Classification assignment has its own Catalog foundation switch on all supported records.
        if (
            resource_id is not None
            and resource_type in {"data_asset", "data_product", "critical_data_element"}
            and policy.can_manage_classification_assignments(actor)
        ):
            result.manage_classification = availability(
                db,
                actor,
                ContributionSubject.CLASSIFICATION_ASSIGNMENT,
                scope.domain_id,
            ).allowed
        decision = availability(db, actor, scope.subject, scope.domain_id)
        if (
            decision.allowed
            and resource_id is not None
            and resource_type
            in {"business_term", "business_object", "business_attribute"}
        ):
            term = db.get(BusinessTerm, resource_id)
            working = (
                db.get(BusinessTermRevision, term.working_revision_id)
                if term is not None and term.working_revision_id is not None
                else None
            )
            if working is not None and term is not None:
                # Shared working content retains its own business kind until publication, including when the served revision has another kind.
                draft_scope = term_destination_scope(db, term.glossary_id, working.kind)
                decision = availability(
                    db, actor, draft_scope.subject, draft_scope.domain_id
                )
        destination_id = domain_id
        if glossary_id is not None:
            destination_glossary = db.get(Glossary, glossary_id)
            if destination_glossary is not None:
                destination_id = destination_glossary.domain_id
        proposed_subject = (
            subject
            if glossary_id is not None or resource_type in ALIASES
            else scope.subject
        )
        if decision.allowed and (
            destination_id is not None or proposed_subject != scope.subject
        ):
            decision = availability(
                db,
                actor,
                proposed_subject,
                destination_id if destination_id is not None else scope.domain_id,
            )
        if decision.allowed and proposed_subject in {
            ContributionSubject.BUSINESS_OBJECT,
            ContributionSubject.BUSINESS_ATTRIBUTE,
        }:
            container_id = glossary_id
            if container_id is None and resource_id is not None:
                concept = db.get(BusinessTerm, resource_id)
                container_id = concept.glossary_id if concept else None
            container = (
                db.get(Glossary, container_id) if container_id is not None else None
            )
            if container is not None and not container.is_collection:
                # The first Object also converts an ordinary Glossary into a Collection.
                decision = availability(
                    db, actor, ContributionSubject.GLOSSARY, container.domain_id
                )
        if (
            decision.allowed
            and resource_type in {"glossary", "collection"}
            and resource_id is not None
            and destination_id is not None
        ):
            container = db.get(Glossary, resource_id)
            if container is not None:
                child_scopes = glossary_content_transition_scopes(
                    db, container, destination_id
                )
                if child_scopes:
                    decision = contribution_decision(
                        db,
                        actor,
                        authorized=True,
                        action=ContributionAction.EDIT,
                        scopes=child_scopes,
                    )
        if not decision.allowed:
            # Reads and explicit safe-stop rejections remain independent from authoring availability.
            for name in type(result).model_fields:
                if name not in {
                    "resource_type",
                    "read",
                    "read_contribution_history",
                    "reject_access_request",
                    "contribution_restriction",
                    "manage_logical_mappings",
                    "manage_classification",
                }:
                    setattr(result, name, False)
            result.contribution_restriction = decision.denial
    elif resource_id is None and result.create and resource_type == "data_asset":
        # Administrators can author genuinely unassigned Assets; other custodians need a permitted managed Source.
        sources = writable_source_ids(db, actor)
        result.create = (
            policy.is_admin(actor)
            or db.scalar(
                select(SourceSystem.id)
                .where(
                    SourceSystem.id.in_(sources or set()),
                    SourceSystem.is_active.is_(True),
                    contributing_domains(
                        ContributionSubject.DATA_ASSET,
                        SourceSystem.data_domain_id.expression,
                    ),
                )
                .limit(1)
            )
            is not None
        )
    elif resource_id is None and result.create:
        # Global Create depends on any eligible destination, never the currently selected overview filter.
        result.create = any(
            effective_capabilities(db, actor, resource_type, domain_id=identity).create
            for identity in db.scalars(
                select(Domain.id).where(
                    contributing_domains(subject, Domain.id.expression)
                )
            )
        )
        if resource_type == "logical_data_model":
            from app.logical_data_models.import_service import _application_domain_ids

            result.create = result.create or bool(_application_domain_ids(db, actor))
        if resource_type == "critical_data_element":
            result.create = result.create or policy.is_admin(actor)
    return result


def _special_capabilities(
    db: Session,
    actor: User,
    resource_type: ResourceType,
    resource_id: int | None,
    domain_id: int | None,
) -> EffectiveCapabilities:
    # Custom editor families retain their established authority rather than acquiring catalogue-wide rights.
    result = EffectiveCapabilities(resource_type=resource_type)
    if resource_id is None:
        result.create = (
            (not actor.is_disabled and bool(actor.id))
            if resource_type == "data_issue"
            else _can_create_in_domain(db, actor, domain_id)
        )
        if resource_type == "logical_data_model" and domain_id is None:
            from app.logical_data_models.import_service import _application_domain_ids

            result.create = result.create or bool(_application_domain_ids(db, actor))
        return result
    if resource_type == "logical_data_model":
        from app.logical_data_models.import_service import can_manage_logical_data_model

        model = db.get(LogicalDataModel, resource_id)
        if model is None:
            raise HTTPException(404, "Logical Data Model not found")
        result.edit = can_manage_logical_data_model(db, actor, model)
        result.manage_relationships = result.edit
    elif resource_type == "business_rule":
        from app.business_rules.service import read

        row = read(db, actor, resource_id)
        result.edit = row.is_latest_version and policy.can_manage_business_rule(
            db, actor, row.data_domain.id
        )
        result.manage_relationships = result.edit
    elif resource_type == "data_issue":
        from app.data_issues.service import read_issue

        row = read_issue(db, actor, resource_id)
        result.edit = "edit" in row.allowed_actions
        result.manage_relationships = "manage_subjects" in row.allowed_actions
    else:
        from app.critical_data_elements.service import permissions

        rights = permissions(db, actor, resource_id)
        result.edit = rights.edit
        result.archive = rights.retire
        result.restore = rights.reactivate
    return result


def _permission_capabilities(
    db: Session,
    actor: User,
    resource_type: ResourceType,
    *,
    resource_id: int | None = None,
    domain_id: int | None = None,
    glossary_id: int | None = None,
    data_product_id: int | None = None,
    source_system_id: int | None = None,
) -> EffectiveCapabilities:
    result = EffectiveCapabilities(resource_type=resource_type)

    if resource_type == "platform_administration":
        result.create = policy.is_admin(actor)
        result.edit = result.create
        result.delete = result.create
        result.manage_ownership = result.create
        return result

    if resource_type == "data_management_maturity":
        result.read = policy.can_read_data_management_maturity(actor)
        return result

    if resource_type == "domain":
        if resource_id is None:
            result.create = policy.can_create_domain(actor)
            result.manage_ownership = policy.can_transfer_data_domain_ownership(actor)
            return result
        domain = _required_resource(db, Domain, resource_id, "Domain")
        result.edit = policy.can_manage_domain_record(db, domain, actor)
        result.delete = result.edit
        result.manage_stewards = policy.can_manage_domain_stewards(db, domain, actor)
        result.manage_ownership = policy.can_transfer_data_domain_ownership(actor)
        return result

    if resource_type == "glossary":
        if resource_id is None:
            result.create = _can_create_in_domain(db, actor, domain_id)
            result.manage_ownership = policy.is_admin(actor)
            return result
        glossary = get_readable_glossary(db, resource_id, actor)
        manageable = policy.can_manage_glossary(db, glossary, actor)
        result.edit = manageable
        result.delete = manageable
        result.manage_relationships = manageable
        result.manage_ownership = policy.is_admin(actor)
        return result

    if resource_type == "business_term":
        if resource_id is None:
            target_glossary = (
                db.get(Glossary, glossary_id) if glossary_id is not None else None
            )
            result.create = (
                target_glossary is not None
                and policy.can_create_business_term(db, target_glossary, actor)
            )
            # Authors may publish the first revision immediately when destination governance permits it.
            result.publish = (
                result.create
                and target_glossary is not None
                and policy.can_publish_business_term_in_glossary(
                    db, target_glossary, actor
                )
            )
            result.manage_ownership = policy.is_admin(actor)
            return result
        term = readable_term(db, resource_id, actor)
        manageable = policy.can_manage_business_term(db, term, actor)
        governance = policy.can_publish_business_term(db, term, actor)
        result.edit = manageable
        result.publish = governance and term.working_revision_id is not None
        result.archive = governance and not term.archived
        result.restore = governance and term.archived
        result.manage_relationships = manageable
        result.manage_ownership = policy.is_admin(actor)
        return result

    if resource_type == "data_product":
        if resource_id is None:
            result.create = (
                policy.can_create_data_product(db, actor, domain_id)
                if domain_id is not None
                else policy.can_manage_any_catalog_domain(db, actor)
            )
            result.manage_ownership = policy.can_transfer_data_product_ownership(actor)
            result.certify = policy.can_certify_data_product(actor)
            return result
        product = _required_resource(db, DataProduct, resource_id, "Data product")
        manageable = policy.can_manage_data_product(db, product, actor)
        result.edit = manageable
        result.delete = policy.can_delete_data_product(actor)
        result.manage_assets = manageable
        result.link_business_terms = manageable
        result.manage_ownership = policy.can_transfer_data_product_ownership(actor)
        result.certify = policy.can_certify_data_product(actor)
        return result

    if resource_type == "use_case":
        if resource_id is None:
            result.create = _can_create_use_case(db, actor, domain_id)
            result.manage_ownership = policy.can_transfer_use_case_ownership(actor)
            return result
        use_case = _required_resource(db, UseCase, resource_id, "Use case")
        result.edit = policy.can_manage_use_case(db, use_case, actor)
        result.manage_ownership = policy.can_transfer_use_case_ownership(actor)
        return result

    if resource_type == "data_use_contract":
        if resource_id is None:
            result.submit_access_request = policy.can_submit_data_use_contract(actor)
            return result
        contract = read_data_use_contract(resource_id, db, actor)
        approvals = list(
            db.scalars(
                select(DataUseContractDataProduct).where(
                    DataUseContractDataProduct.data_use_contract_id == contract.id
                )
            )
        )
        result.edit_pending_request = (
            policy.can_update_data_use_contract(contract, actor)
            and contract.status != "implemented"
            and all(row.approval_status == "pending" for row in approvals)
        )
        approval = next(
            (row for row in approvals if row.data_product_id == data_product_id), None
        )
        if approval is not None and (
            contract.status != "implemented" and approval.approval_status == "pending"
        ):
            result.approve_access_request = (
                policy.can_decide_data_use_contract_approval(approval, actor)
                or policy.can_override_data_use_contract_approval(actor)
            )
            result.reject_access_request = policy.can_decide_data_use_contract_approval(
                approval, actor
            )
        return result

    if resource_type == "data_asset":
        # Expose the same canonical-source policy used by every Asset write operation.
        if resource_id is None:
            allowed = writable_source_ids(db, actor)
            result.create = allowed is None or (
                source_system_id in allowed
                if source_system_id is not None
                else bool(allowed)
            )
            return result
        asset = db.get(Asset, resource_id)
        if asset is None:
            raise HTTPException(404, "Asset not found")
        manageable = can_manage_data_asset(db, actor, asset)
        result.edit = manageable
        result.delete = manageable
        result.manage_ownership = manageable
        result.manage_relationships = manageable
        result.manage_assets = manageable
        result.manage_logical_mappings = (
            manageable
            and asset.asset_type.code in {"table", "collection", "column", "field"}
            and _existing_asset_mapping_scopes_allow(db, asset.id)
            and availability(
                db,
                actor,
                ContributionSubject.LOGICAL_MAPPING,
                asset.resolve_domain_id(),
            ).allowed
        )
        return result

    if resource_type == "source_system":
        from app.source_systems.filter_group_service import (
            can_read_source_system_filter_groups,
        )

        # Owner rights are limited to sources in canonical owned branches; Asset custody stays separate.
        result.create = can_create_source_system(db, actor)
        if resource_id is None:
            result.access_filter_groups = isinstance(
                actor, User
            ) and can_read_source_system_filter_groups(db, actor)
            result.edit = result.create
            result.scan = policy.is_admin(actor) or bool(owner_domain_ids(db, actor))
            result.edit_description = result.scan
            return result
        source = db.get(SourceSystem, resource_id)
        if source is None:
            raise HTTPException(404, "Source system not found")
        result.access_filter_groups = isinstance(
            actor, User
        ) and can_read_source_system_filter_groups(db, actor, source)
        result.edit_description = can_operate_source_system(db, actor, source)
        # Source managers can scan only systems with a scan workflow.
        result.scan = (
            result.edit_description and source.source_type != MANUAL_SOURCE_TYPE
        )
        result.edit = can_manage_source_system(db, actor, source)
        result.delete = result.edit
        result.manage_assets = can_manage_source_assets(db, actor, resource_id)
        return result

    if resource_type == "technical_metadata":
        result.create = policy.can_administer_technical_metadata(actor)
        result.edit = result.create
        result.delete = result.create
        result.manage_assets = result.create
        return result

    raise AssertionError(f"Unhandled resource type: {resource_type}")


def _existing_asset_mapping_scopes_allow(db: Session, asset_id: int) -> bool:
    # Replacing or unlinking a representation also changes its existing Model scopes, even if the destination permits contributions.
    restricted = ~contributing_domains(
        ContributionSubject.LOGICAL_MAPPING, LogicalDataModel.data_domain_id.expression
    )
    entities = (
        select(literal(1))
        .select_from(LogicalDataModel)
        .join(LogicalEntity, LogicalEntity.logical_data_model_id == LogicalDataModel.id)
        .join(
            LogicalEntityAssetMapping,
            LogicalEntityAssetMapping.logical_entity_id == LogicalEntity.id,
        )
        .where(
            LogicalEntityAssetMapping.asset_id == asset_id,
            LogicalEntityAssetMapping.status == "active",
            restricted,
        )
    )
    attributes = (
        select(literal(1))
        .select_from(LogicalDataModel)
        .join(LogicalEntity, LogicalEntity.logical_data_model_id == LogicalDataModel.id)
        .join(LogicalAttribute, LogicalAttribute.logical_entity_id == LogicalEntity.id)
        .join(
            LogicalAttributeAssetMapping,
            LogicalAttributeAssetMapping.logical_attribute_id == LogicalAttribute.id,
        )
        .where(
            LogicalAttributeAssetMapping.asset_id == asset_id,
            LogicalAttributeAssetMapping.status == "active",
            restricted,
        )
    )
    return db.scalar(entities.union(attributes).limit(1)) is None


def effective_capabilities_for_resources(
    db: Session,
    actor: User,
    resource_type: ResourceType,
    resource_ids: list[int],
) -> EffectiveCapabilitiesPage:
    return EffectiveCapabilitiesPage(
        resource_type=resource_type,
        items=[
            EffectiveCapabilityItem(
                resource_id=resource_id,
                capabilities=effective_capabilities(
                    db, actor, resource_type, resource_id=resource_id
                ),
            )
            for resource_id in resource_ids
        ],
    )


def _can_create_in_domain(db: Session, actor: User, domain_id: int | None) -> bool:
    if domain_id is not None:
        return policy.can_manage_catalog_domain(db, actor, domain_id)
    return policy.can_manage_any_catalog_domain(db, actor)


def effective_capabilities_for_domains(
    db: Session, actor: User, resource_type: ResourceType, domain_ids: list[int]
) -> EffectiveCapabilitiesPage:
    """Resolve editor destination permissions with one query for a bounded domain batch."""
    subject = SUBJECTS[resource_type]
    action = availability_action(subject)
    # Project each Data Domain's contribution setting alongside its existing authorization facts.
    rows = db.execute(
        select(
            Domain.id,
            Domain.functional_owner_id,
            responsibility_in_domain(actor, Domain.id.expression),
            contributing_domains(subject, Domain.id.expression),
        ).where(Domain.id.in_(domain_ids))
    ).all()
    contexts = {
        identifier: (owner_id, governed, enabled)
        for identifier, owner_id, governed, enabled in rows
    }
    items = []
    for identifier in dict.fromkeys(domain_ids):
        # Missing domains cannot become editable; functional ownership applies only to Use Cases.
        context = contexts.get(identifier)
        allowed = context is not None and (
            (resource_type == "data_issue" and not actor.is_disabled)
            or policy.is_admin(actor)
            or context[1]
            or (resource_type == "use_case" and context[0] == actor.id)
        )
        if actor.is_disabled:
            denial = ContributionDenial(
                code="PERMISSION_REQUIRED",
                message="You do not have permission to perform this action.",
                action=action,
            )
        else:
            denial = domain_contribution_denial(
                action,
                CONTRIBUTION_RULES[subject].group,
                identifier,
                context[2] if context is not None else None,
            )
        items.append(
            EffectiveCapabilityItem(
                resource_id=identifier,
                capabilities=EffectiveCapabilities(
                    resource_type=resource_type,
                    create=allowed and denial is None,
                    contribution_restriction=denial,
                    manage_ownership=policy.is_admin(actor) and denial is None,
                    certify=resource_type == "data_product"
                    and policy.is_admin(actor)
                    and denial is None,
                ),
            )
        )
    return EffectiveCapabilitiesPage(resource_type=resource_type, items=items)


def _can_create_use_case(db: Session, actor: User, domain_id: int | None) -> bool:
    if domain_id is not None:
        return policy.can_create_use_case(db, actor, domain_id)
    if policy.is_admin(actor) or policy.can_manage_any_catalog_domain(db, actor):
        return True
    return (
        db.scalar(
            select(Domain.id).where(Domain.functional_owner_id == actor.id).limit(1)
        )
        is not None
    )


Resource = TypeVar(
    "Resource",
    Domain,
    Glossary,
    BusinessTerm,
    DataProduct,
    UseCase,
    DataUseContract,
)


def _required_resource[
    Resource: (Domain, Glossary, BusinessTerm, DataProduct, UseCase, DataUseContract)
](db: Session, model: type[Resource], resource_id: int, label: str) -> Resource:
    resource = db.get(model, resource_id)
    if resource is None:
        raise HTTPException(status_code=404, detail=f"{label} not found")
    return resource
