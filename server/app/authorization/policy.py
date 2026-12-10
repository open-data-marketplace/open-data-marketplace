"""Effective capability rules for Marketplace resources and workflows.

Enabled, signed-in people share catalogue read access across ownership and domains.
These capabilities govern maintenance, workflow actions and administrative surfaces;
Private glossaries additionally restrict reads to their owner, administrators and
the exact-domain governance team; public draft terms remain readable by Guests.
Independent agents retain their separately configured domain and tool authority.
"""

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.application_domains.model import ApplicationDomain
from app.authorization import domain_scope
from app.authorization.principal import AgentPrincipal, Principal
from app.business_terms.models.term import BusinessTerm
from app.data_products.model import DataProduct
from app.data_use_contracts.models import (
    DataUseContract,
    DataUseContractDataProduct,
)
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.use_cases.model import UseCase
from app.users.domain_responsibility import DomainResponsibilityRole
from app.users.model import User
from app.users.roles import ADMIN_ROLES, MATURITY_ROLES


def is_admin(actor: Principal) -> bool:
    return isinstance(actor, User) and actor.role in ADMIN_ROLES


def can_read_user_account(actor: User | None, user_id: int) -> bool:
    # Private account fields belong to the account holder and platform administrators.
    return actor is not None and (actor.id == user_id or is_admin(actor))


def can_manage_tags(actor: Principal) -> bool:
    # Shared Tag definitions are governed at platform level.
    return is_admin(actor)


def can_manage_classification_assignments(actor: Principal) -> bool:
    # Platform administrators own direct confidentiality decisions and their impact review.
    return is_admin(actor)


def can_read_data_management_maturity(actor: Principal) -> bool:
    """Grant enterprise analysis only to administrators or explicitly trusted principals."""
    if isinstance(actor, AgentPrincipal):
        return "data_management_maturity:read" in actor.permissions
    return isinstance(actor, User) and actor.role in MATURITY_ROLES


def require_admin(
    actor: Principal, detail: str = "Only admins can perform this action"
) -> None:
    require_platform_role(actor, set(ADMIN_ROLES), detail)


def require_platform_role(
    actor: Principal, roles: set[str], detail: str = "You cannot perform this action"
) -> None:
    if not isinstance(actor, User) or actor.role not in roles:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


def has_domain_responsibility(
    db: Session,
    actor: Principal,
    domain_id: int,
    roles: tuple[DomainResponsibilityRole, ...] = domain_scope.GOVERNANCE_ROLES,
) -> bool:
    if is_admin(actor):
        return True
    return domain_scope.has_domain_responsibility(db, actor, domain_id, roles)


def can_create_domain(actor: Principal) -> bool:
    return is_admin(actor)


def can_create_subdomain(parent: Domain, actor: Principal) -> bool:
    # Creation is scoped to the immediate parent, even when the child names a different owner.
    return can_manage_domain(parent, actor)


def can_transfer_data_domain_ownership(actor: Principal) -> bool:
    # Ownership transfer updates the canonical domain owner and its responsibility record.
    return is_admin(actor)


def can_manage_domain(domain: Domain, actor: Principal) -> bool:
    return is_admin(actor) or (
        isinstance(actor, User) and domain.functional_owner_id == actor.id
    )


def can_manage_domain_record(db: Session, domain: Domain, actor: Principal) -> bool:
    # Parent Owners can maintain direct child records, not their governed content or stewards.
    if can_manage_domain(domain, actor):
        return True
    parent = (
        db.get(Domain, domain.parent_domain_id)
        if domain.parent_domain_id is not None
        else None
    )
    return parent is not None and can_manage_domain(parent, actor)


def can_manage_domain_stewards(db: Session, domain: Domain, actor: Principal) -> bool:
    return can_manage_domain(domain, actor) or has_domain_responsibility(
        db, actor, domain.id, ("lead_data_steward",)
    )


def can_read_shared_data_domain_activity(
    db: Session, domain: Domain, actor: Principal
) -> bool:
    # The shared activity feed follows exact-domain governance or canonical ownership.
    return can_manage_domain(domain, actor) or can_manage_catalog_domain(
        db, actor, domain.id
    )


def can_manage_catalog_domain(db: Session, actor: Principal, domain_id: int) -> bool:
    return has_domain_responsibility(db, actor, domain_id)


def can_manage_business_rule(db: Session, actor: Principal, domain_id: int) -> bool:
    # Rule authority follows the exact governing Data Domain across every version and evidence link.
    return can_manage_catalog_domain(db, actor, domain_id)


def can_manage_glossary(db: Session, glossary: Glossary, actor: Principal) -> bool:
    return can_manage_catalog_domain(db, actor, glossary.domain_id)


def can_create_business_term(db: Session, glossary: Glossary, actor: Principal) -> bool:
    # New terms are governed by the Data Domain of their destination glossary.
    return can_manage_glossary(db, glossary, actor)


def can_manage_business_term(db: Session, term: BusinessTerm, actor: Principal) -> bool:
    glossary = db.get(Glossary, term.glossary_id)
    return glossary is not None and can_manage_catalog_domain(
        db, actor, glossary.domain_id
    )


def can_publish_business_term(
    db: Session, term: BusinessTerm, actor: Principal
) -> bool:
    # Existing and newly created Terms share the publication authority of their Glossary.
    glossary = db.get(Glossary, term.glossary_id)
    return glossary is not None and can_publish_business_term_in_glossary(
        db, glossary, actor
    )


def can_publish_business_term_in_glossary(
    db: Session, glossary: Glossary, actor: Principal
) -> bool:
    # Publication authority is known before the first Term revision exists.
    if is_admin(actor):
        return True
    return has_domain_responsibility(
        db, actor, glossary.domain_id, domain_scope.PUBLICATION_ROLES
    )


def can_create_data_product(db: Session, actor: Principal, domain_id: int) -> bool:
    # Creation follows the governance team of the destination Data Domain.
    return can_manage_catalog_domain(db, actor, domain_id)


def can_manage_data_product(
    db: Session, product: DataProduct, actor: Principal
) -> bool:
    return can_manage_catalog_domain(db, actor, product.domain_id)


def can_publish_data_product(db: Session, actor: Principal, domain_id: int) -> bool:
    # Publication decisions are reserved for the exact-domain publication team.
    return has_domain_responsibility(
        db, actor, domain_id, domain_scope.PUBLICATION_ROLES
    )


def can_certify_data_product(actor: Principal) -> bool:
    # Certification is an administrator decision independent of catalogue editing.
    return is_admin(actor)


def can_delete_data_product(actor: Principal) -> bool:
    # Deletion authority is separate from the rule retaining published history.
    return is_admin(actor)


def can_transfer_data_product_ownership(actor: Principal) -> bool:
    # Assigning another Product Owner requires administrator authority.
    return is_admin(actor)


def can_acknowledge_data_product_ownership(product: DataProduct, actor: User) -> bool:
    # Only the named current or pending owner may accept their own assignment.
    return actor.id in (
        product.data_product_owner_id,
        product.pending_data_product_owner_id,
    )


def can_create_use_case(db: Session, actor: Principal, domain_id: int) -> bool:
    # Creation follows the same domain governance and functional ownership as editing.
    return can_manage_use_case_domain(db, actor, domain_id)


def can_manage_use_case(db: Session, use_case: UseCase, actor: Principal) -> bool:
    return can_manage_use_case_domain(db, actor, use_case.domain_id)


def can_manage_use_case_domain(db: Session, actor: Principal, domain_id: int) -> bool:
    if is_admin(actor):
        return True
    domain = db.get(Domain, domain_id)
    return (
        domain is not None
        and isinstance(actor, User)
        and domain.functional_owner_id == actor.id
    ) or has_domain_responsibility(db, actor, domain_id)


def can_transfer_use_case_ownership(actor: Principal) -> bool:
    # Operational Use Case ownership is assigned by administrators.
    return is_admin(actor)


def can_manage_any_catalog_domain(db: Session, actor: Principal) -> bool:
    return is_admin(actor) or domain_scope.has_any_governance_responsibility(db, actor)


def can_submit_data_use_contract(actor: Principal) -> bool:
    """People and explicitly granted agents may request governed usage; owners decide."""
    return (isinstance(actor, User) and actor.id > 0) or (
        isinstance(actor, AgentPrincipal)
        and "data_product_execute_access_request.submit" in actor.permissions
    )


def is_data_use_contract_requester(contract: DataUseContract, actor: Principal) -> bool:
    # Requester-only operations belong to the human recorded on the original contract.
    return isinstance(actor, User) and contract.requested_by_user_id == actor.id


def can_update_data_use_contract(contract: DataUseContract, actor: Principal) -> bool:
    # Administrators can edit eligible legacy request terms as well as the original requester.
    return is_admin(actor) or is_data_use_contract_requester(contract, actor)


def can_decide_data_use_contract_approval(
    approval: DataUseContractDataProduct, actor: Principal
) -> bool:
    return isinstance(actor, User) and approval.data_product_owner_id == actor.id


def can_edit_data_use_contract_scope(
    approval: DataUseContractDataProduct, actor: Principal
) -> bool:
    # Administrators may record governed addendums without taking over the copied owner's accountability.
    return is_admin(actor) or can_decide_data_use_contract_approval(approval, actor)


def can_override_data_use_contract_approval(actor: Principal) -> bool:
    # The explicit administrator path can approve a pending assignment with a reason.
    return is_admin(actor)


def can_delete_data_use_contract(actor: Principal) -> bool:
    # Deletion is an administrator action, independent of requester or approval ownership.
    return is_admin(actor)


def can_retry_data_use_contract_deployment(actor: Principal) -> bool:
    # Requeuing an outstanding deployment is operational administration.
    return is_admin(actor)


def can_create_application_domain(actor: Principal) -> bool:
    # Administrators establish a new Application Domain and its canonical owner.
    return is_admin(actor)


def can_manage_application_domain(domain: ApplicationDomain, actor: Principal) -> bool:
    # Domain-record and roster authority use this exact domain, not an inherited branch.
    return is_admin(actor) or (
        isinstance(actor, User) and domain.application_domain_owner_id == actor.id
    )


def can_transfer_application_domain_ownership(actor: Principal) -> bool:
    # Transferring the canonical owner changes who can operate the branch.
    return is_admin(actor)


def can_administer_technical_metadata(actor: Principal) -> bool:
    return is_admin(actor)
