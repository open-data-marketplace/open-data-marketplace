"""Manage accountable application domains and their three-level hierarchy."""

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import UserApplicationDomainResponsibility
from app.application_domains.schemas import (
    ApplicationDomainSourceSystem,
    ApplicationDomainSourceSystemPage,
    ApplicationDomainWrite,
    ExplorerSourceSystem,
    ExplorerSourceSystemPage,
)
from app.audit.service import set_audit_actor
from app.authorization import policy
from app.core.database.locks import lock_transaction
from app.source_systems.model import SourceSystem
from app.users.model import User

MAX_APPLICATION_DOMAIN_LEVELS = 3


def list_explorer_sources(
    db: Session, offset: int, limit: int
) -> ExplorerSourceSystemPage:
    # Unassigned sources remain searchable catalogue records, never children of the visual root.
    return ExplorerSourceSystemPage(
        total=db.scalar(select(func.count(SourceSystem.id))) or 0,
        items=[
            ExplorerSourceSystem.model_validate(source)
            for source in db.scalars(
                select(SourceSystem)
                .order_by(SourceSystem.name, SourceSystem.id)
                .offset(offset)
                .limit(limit)
            ).all()
        ],
    )


def list_domain_source_systems(
    domain_id: int, db: Session, offset: int, limit: int
) -> ApplicationDomainSourceSystemPage:
    # Count and page only direct associations; unassigned and sibling sources are excluded.
    get_application_domain_or_404(domain_id, db)
    condition = SourceSystem.application_domain_id == domain_id
    total = db.scalar(select(func.count(SourceSystem.id)).where(condition)) or 0
    rows = db.scalars(
        select(SourceSystem)
        .where(condition)
        .order_by(SourceSystem.name, SourceSystem.id)
        .offset(offset)
        .limit(limit)
    ).all()
    return ApplicationDomainSourceSystemPage(
        items=[ApplicationDomainSourceSystem.model_validate(row) for row in rows],
        total=total,
    )


def lock_application_domain_hierarchy(db: Session) -> dict[int, ApplicationDomain]:
    # Acquire the fence before taking a fresh snapshot so a waiting move also sees new children.
    lock_transaction(db.connection(), "marketplace:application-domain-hierarchy")
    domains = db.scalars(
        select(ApplicationDomain)
        .order_by(ApplicationDomain.id)
        .with_for_update(of=ApplicationDomain)
        .execution_options(populate_existing=True)
    ).all()
    return {domain.id: domain for domain in domains}


def validate_parent_application_domain(
    parent_application_domain_id: int | None,
    domain_id: int | None,
    hierarchy: dict[int, ApplicationDomain],
) -> None:
    # Validate against the locked hierarchy so concurrent moves cannot combine into a cycle.
    if domain_id is not None and parent_application_domain_id == domain_id:
        raise HTTPException(
            status_code=422, detail="An application domain cannot be its own parent"
        )
    if (
        parent_application_domain_id is not None
        and parent_application_domain_id not in hierarchy
    ):
        raise HTTPException(
            status_code=422,
            detail="Parent application domain must be an existing application domain",
        )

    # The destination's ancestor chain must never lead back to the moved domain.
    ancestor_id = parent_application_domain_id
    ancestors = {domain_id} if domain_id is not None else set()
    parent_depth = 0
    while ancestor_id is not None:
        if ancestor_id in ancestors:
            raise HTTPException(
                status_code=422,
                detail="An application domain hierarchy cannot contain cycles",
            )
        ancestors.add(ancestor_id)
        parent_depth += 1
        ancestor_id = hierarchy[ancestor_id].parent_application_domain_id

    # Moving a branch must also keep its deepest descendant within the level limit.
    height = 1
    descendants = {domain_id} if domain_id is not None else set()
    frontier = set(descendants)
    while frontier:
        children = {
            identifier
            for identifier, domain in hierarchy.items()
            if domain.parent_application_domain_id in frontier
        }
        if children.intersection(descendants):
            raise HTTPException(
                status_code=422,
                detail="An application domain hierarchy cannot contain cycles",
            )
        if not children:
            break
        descendants.update(children)
        frontier = children
        height += 1
    if parent_depth + height > MAX_APPLICATION_DOMAIN_LEVELS:
        raise HTTPException(
            status_code=422,
            detail="An application domain hierarchy cannot exceed 3 levels",
        )


def get_application_domain_or_404(domain_id: int, db: Session) -> ApplicationDomain:
    # Missing application domains have the same response on all detail operations.
    domain = db.get(ApplicationDomain, domain_id)
    if domain is None:
        raise HTTPException(status_code=404, detail="Application domain not found")
    return domain


def require_management(domain: ApplicationDomain, current_user: User) -> None:
    # Responsibility for a different application or data domain grants no authority.
    if not policy.can_manage_application_domain(domain, current_user):
        raise HTTPException(
            status_code=403, detail="You cannot manage this application domain"
        )


def validate_owner(owner_id: int, db: Session) -> None:
    # Ownership always identifies an existing person, rather than a free-text label.
    if db.get(User, owner_id) is None:
        raise HTTPException(
            status_code=422, detail="Application domain owner must be an existing user"
        )


def commit_changes(db: Session) -> None:
    # Constraint conflicts roll back the entire change and expose no database details.
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="Application domain could not be saved"
        ) from None


def create_application_domain(
    data: ApplicationDomainWrite, db: Session, current_user: User
) -> ApplicationDomain:
    # Administrators establish application domains and assign their accountable owners.
    if not policy.can_create_application_domain(current_user):
        raise HTTPException(403, "Only admins can create application domains")
    set_audit_actor(db, current_user)
    validate_owner(data.application_domain_owner_id, db)
    hierarchy = lock_application_domain_hierarchy(db)
    validate_parent_application_domain(
        data.parent_application_domain_id, None, hierarchy
    )
    domain = ApplicationDomain(**data.model_dump())
    db.add(domain)
    # The owner responsibility is a projection of the canonical owner field, saved atomically.
    db.add(
        UserApplicationDomainResponsibility(
            application_domain=domain,
            user_id=data.application_domain_owner_id,
            role="application_domain_owner",
            created_by_user_id=current_user.id,
        )
    )
    commit_changes(db)
    db.refresh(domain)
    return domain


def list_application_domains(
    db: Session, offset: int = 0, limit: int = 100
) -> list[ApplicationDomain]:
    # Stable, bounded discovery is available to every signed-in person.
    return list(
        db.scalars(
            select(ApplicationDomain)
            .order_by(ApplicationDomain.id)
            .offset(offset)
            .limit(limit)
        ).all()
    )


def update_application_domain(
    domain_id: int, data: ApplicationDomainWrite, db: Session, current_user: User
) -> ApplicationDomain:
    # Read current ownership and parents under the same locks as concurrent moves.
    set_audit_actor(db, current_user)
    hierarchy = lock_application_domain_hierarchy(db)
    domain = hierarchy.get(domain_id)
    if domain is None:
        raise HTTPException(status_code=404, detail="Application domain not found")
    require_management(domain, current_user)
    if (
        not policy.can_transfer_application_domain_ownership(current_user)
        and data.application_domain_owner_id != domain.application_domain_owner_id
    ):
        raise HTTPException(
            status_code=403,
            detail="Only admins can transfer application domain ownership",
        )
    validate_owner(data.application_domain_owner_id, db)
    # Explicit null promotes a branch to a root; omission retains its existing parent.
    if "parent_application_domain_id" in data.model_fields_set:
        validate_parent_application_domain(
            data.parent_application_domain_id, domain.id, hierarchy
        )
        domain.parent_application_domain_id = data.parent_application_domain_id
    domain.name = data.name
    domain.description = data.description
    if domain.application_domain_owner_id != data.application_domain_owner_id:
        # Transfer accountability without discarding anyone's separately assigned technical custody.
        db.execute(
            delete(UserApplicationDomainResponsibility).where(
                UserApplicationDomainResponsibility.application_domain_id == domain.id,
                UserApplicationDomainResponsibility.role == "application_domain_owner",
            )
        )
        db.add(
            UserApplicationDomainResponsibility(
                application_domain=domain,
                user_id=data.application_domain_owner_id,
                role="application_domain_owner",
                created_by_user_id=current_user.id,
            )
        )
    domain.application_domain_owner_id = data.application_domain_owner_id
    commit_changes(db)
    db.refresh(domain)
    return domain


def delete_application_domain(domain_id: int, db: Session, current_user: User) -> None:
    # Match data domain deletion: remove the complete branch atomically, preserving people.
    set_audit_actor(db, current_user)
    hierarchy = lock_application_domain_hierarchy(db)
    domain = hierarchy.get(domain_id)
    if domain is None:
        raise HTTPException(status_code=404, detail="Application domain not found")
    require_management(domain, current_user)
    identifiers = {domain_id}
    pending = {domain_id}
    while pending:
        pending = {
            identifier
            for identifier, child in hierarchy.items()
            if child.parent_application_domain_id in pending
            and identifier not in identifiers
        }
        identifiers.update(pending)
    try:
        # Detach every branch edge before deleting rows protected by restrictive foreign keys.
        for identifier in identifiers:
            hierarchy[identifier].parent_application_domain_id = None
        db.flush()
        for identifier in identifiers:
            db.delete(hierarchy[identifier])
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="Application domain could not be deleted"
        ) from None
