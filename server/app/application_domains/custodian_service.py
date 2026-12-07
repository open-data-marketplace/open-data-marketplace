"""Application Domain Owners assign technical custody without granting stewardship."""

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import ROLE_LABELS, AssetMetadataRole
from app.application_domains.responsibility import (
    UserApplicationDomainResponsibility as Responsibility,
)
from app.application_domains.schemas import (
    ApplicationDomainCustodianAssignment,
    ApplicationDomainCustodianCreate,
    ApplicationDomainCustodianPermissions,
    ApplicationDomainCustodians,
    ApplicationDomainPerson,
    UserApplicationDomainResponsibilitySummary,
)
from app.application_domains.service import (
    get_application_domain_or_404,
    require_management,
)
from app.audit.service import set_audit_actor
from app.authorization import policy
from app.core.database.expressions import catalogue_text
from app.users.model import User


def require_technical_role(role: AssetMetadataRole) -> None:
    # Reusable service callers cannot use technical assignment operations to alter ownership.
    if role not in ("data_custodian", "data_engineer"):
        raise HTTPException(422, "Choose a supported technical responsibility")


def person(user: User, current_user: User | None) -> ApplicationDomainPerson:
    # Contacts consistently show a person's full name, falling back to their account name.
    return ApplicationDomainPerson(
        id=user.id,
        display_name=" ".join(part for part in (user.firstname, user.lastname) if part)
        or user.username,
        email=user.email if policy.can_read_user_account(current_user, user.id) else "",
    )


def assignment_response(
    assignment: Responsibility, user: User, current_user: User | None
) -> ApplicationDomainCustodianAssignment:
    # The owner role can never be exposed as a removable custodian assignment.
    role = assignment.role
    if role not in ("data_custodian", "data_engineer"):
        raise ValueError("Ownership is not a removable technical responsibility")
    return ApplicationDomainCustodianAssignment(
        id=assignment.id,
        role=role,
        created_at=assignment.created_at,
        user=person(user, current_user),
    )


def read_custodians(
    domain_id: int, db: Session, current_user: User | None
) -> ApplicationDomainCustodians:
    # Everyone, including anonymous visitors, can find both accountable and technical contacts.
    domain = get_application_domain_or_404(domain_id, db)
    owner = db.get(User, domain.application_domain_owner_id)
    if owner is None:
        raise HTTPException(409, "The application domain owner is unavailable")
    rows = db.execute(
        select(Responsibility, User)
        .join(User, User.id == Responsibility.user_id)
        .where(
            Responsibility.application_domain_id == domain.id,
            Responsibility.role.in_(("data_custodian", "data_engineer")),
        )
        .order_by(Responsibility.created_at, Responsibility.id)
    ).all()
    return ApplicationDomainCustodians(
        application_domain_owner=person(owner, current_user),
        assignments=[
            assignment_response(assignment, user, current_user)
            for assignment, user in rows
        ],
        permissions=ApplicationDomainCustodianPermissions(
            can_manage_custodians=current_user is not None
            and policy.can_manage_application_domain(domain, current_user)
        ),
    )


def search_candidates(
    domain_id: int,
    search: str,
    db: Session,
    current_user: User,
    role: AssetMetadataRole = "data_custodian",
) -> list[ApplicationDomainPerson]:
    # Only the responsible owner or an administrator can select new technical contacts.
    domain = get_application_domain_or_404(domain_id, db)
    require_management(domain, current_user)
    require_technical_role(role)
    statement = select(User).where(
        User.is_disabled.is_(False),
        ~select(Responsibility.id)
        .where(
            Responsibility.application_domain_id == domain_id,
            Responsibility.user_id == User.id,
            Responsibility.role == role,
        )
        .exists(),
    )
    if query := search.strip():
        pattern = f"%{query}%"
        statement = statement.where(
            or_(
                User.username.ilike(pattern),
                catalogue_text(func.concat(User.firstname, " ", User.lastname)).ilike(
                    pattern
                ),
            )
        )
    return [
        person(user, current_user)
        for user in db.scalars(
            statement.order_by(User.firstname, User.lastname, User.id).limit(20)
        )
    ]


def lock_managed_domain(
    domain_id: int, db: Session, current_user: User
) -> ApplicationDomain:
    # Serialize assignment changes with owner transfers and domain deletion before checking authority.
    domain = db.get(
        ApplicationDomain, domain_id, with_for_update=True, populate_existing=True
    )
    if domain is None:
        raise HTTPException(404, "Application domain not found")
    require_management(domain, current_user)
    return domain


def add_custodian(
    domain_id: int,
    data: ApplicationDomainCustodianCreate,
    db: Session,
    current_user: User,
) -> ApplicationDomainCustodianAssignment:
    # The same person can carry technical custody in multiple independent application domains.
    set_audit_actor(db, current_user)
    domain = lock_managed_domain(domain_id, db, current_user)
    user = db.get(User, data.user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    if user.is_disabled:
        raise HTTPException(422, "Choose an enabled user for this responsibility")
    if (
        db.scalar(
            select(Responsibility.id).where(
                Responsibility.application_domain_id == domain.id,
                Responsibility.user_id == user.id,
                Responsibility.role == data.role,
            )
        )
        is not None
    ):
        raise HTTPException(
            409,
            f"This user is already a {ROLE_LABELS[data.role].lower()} for this application domain",
        )
    assignment = Responsibility(
        application_domain_id=domain.id,
        user_id=user.id,
        role=data.role,
        created_by_user_id=current_user.id,
    )
    db.add(assignment)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "The responsibility assignment conflicts with existing data"
        ) from None
    db.refresh(assignment)
    return assignment_response(assignment, user, current_user)


def remove_custodian(
    domain_id: int,
    assignment_id: int,
    db: Session,
    current_user: User,
    role: AssetMetadataRole = "data_custodian",
) -> None:
    # Domain-scoped lookup protects other domains and the canonical owner responsibility.
    set_audit_actor(db, current_user)
    lock_managed_domain(domain_id, db, current_user)
    require_technical_role(role)
    assignment = db.scalar(
        select(Responsibility).where(
            Responsibility.id == assignment_id,
            Responsibility.application_domain_id == domain_id,
            Responsibility.role == role,
        )
    )
    if assignment is None:
        raise HTTPException(404, "Responsibility assignment not found")
    db.delete(assignment)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "The responsibility could not be removed") from None


def user_responsibilities(
    user_id: int, db: Session
) -> list[UserApplicationDomainResponsibilitySummary]:
    # User profiles show application responsibilities separately from data-domain stewardship.
    return [
        UserApplicationDomainResponsibilitySummary.model_validate(assignment)
        for assignment in db.scalars(
            select(Responsibility)
            .where(Responsibility.user_id == user_id)
            .order_by(
                Responsibility.application_domain_id,
                Responsibility.role,
                Responsibility.id,
            )
        )
    ]
