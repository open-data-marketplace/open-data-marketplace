from fastapi import (
    HTTPException,
    status,
)
from sqlalchemy import delete, func, select
from sqlalchemy.exc import DatabaseError, IntegrityError
from sqlalchemy.orm import Session

from app.activity.service import record_marketplace_view
from app.audit.service import set_audit_actor
from app.authorization import policy
from app.core.database.errors import INVARIANT_CONFLICT_STATES, sqlstate
from app.core.database.expressions import catalogue_text
from app.core.database.transactions import commit_deletion
from app.domains.model import Domain
from app.domains.repository import delete_domain_contents, lock_domain_hierarchy
from app.domains.schemas import (
    DomainStewardAssignmentCreate,
    DomainStewardAssignmentResponse,
    DomainStewardPersonResponse,
    DomainStewardsPermissions,
    DomainStewardsResponse,
    DomainWrite,
    StewardRole,
)
from app.semantic_index.indexing import catalogue
from app.users.domain_responsibility import (
    DomainResponsibilityRole,
    UserDomainResponsibility,
)
from app.users.model import User

_API_TO_RESPONSIBILITY: dict[StewardRole, DomainResponsibilityRole] = {
    "LEAD_DATA_STEWARD": "lead_data_steward",
    "DATA_STEWARD": "steward",
}
_RESPONSIBILITY_TO_API: dict[DomainResponsibilityRole, StewardRole] = {
    responsibility: api_role
    for api_role, responsibility in _API_TO_RESPONSIBILITY.items()
}
MAX_DOMAIN_LEVELS = 3


def get_domain_or_404(domain_id: int, db: Session) -> Domain:
    domain = db.get(Domain, domain_id)
    if domain is None:
        raise HTTPException(status_code=404, detail="Domain not found")
    return domain


def require_domain_access(domain: Domain, current_user: User, db: Session) -> None:
    if not policy.can_manage_domain_record(db, domain, current_user):
        raise HTTPException(status_code=403, detail="You cannot manage this domain")


def validate_domain_owner(owner_id: int, db: Session) -> None:
    if db.get(User, owner_id) is None:
        raise HTTPException(
            status_code=422, detail="Functional owner must be an existing user"
        )


def validate_parent_domain(
    parent_domain_id: int | None,
    domain_id: int | None,
    hierarchy: dict[int, Domain],
) -> None:
    # Validate against the locked hierarchy so concurrent moves cannot combine into a cycle.
    if domain_id is not None and parent_domain_id == domain_id:
        raise HTTPException(status_code=422, detail="A domain cannot be its own parent")
    if parent_domain_id is not None and parent_domain_id not in hierarchy:
        raise HTTPException(
            status_code=422, detail="Parent domain must be an existing domain"
        )

    # The destination's ancestor chain must never lead back to the moved domain.
    ancestor_id = parent_domain_id
    ancestors = {domain_id} if domain_id is not None else set()
    parent_depth = 0
    while ancestor_id is not None:
        if ancestor_id in ancestors:
            raise HTTPException(
                status_code=422, detail="A domain hierarchy cannot contain cycles"
            )
        ancestors.add(ancestor_id)
        parent_depth += 1
        ancestor_id = hierarchy[ancestor_id].parent_domain_id

    # Moving a branch must also keep its deepest descendant within the level limit.
    height = 1
    descendants = {domain_id} if domain_id is not None else set()
    frontier = set(descendants)
    while frontier:
        children = {
            identifier
            for identifier, domain in hierarchy.items()
            if domain.parent_domain_id in frontier
        }
        if children.intersection(descendants):
            raise HTTPException(
                status_code=422, detail="A domain hierarchy cannot contain cycles"
            )
        if not children:
            break
        descendants.update(children)
        frontier = children
        height += 1
    if parent_depth + height > MAX_DOMAIN_LEVELS:
        raise HTTPException(
            status_code=422, detail="A domain hierarchy cannot exceed 3 levels"
        )


def commit_domain(domain: Domain, db: Session) -> Domain:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="Domain could not be saved"
        ) from None
    db.refresh(domain)
    return domain


def create_domain(data: DomainWrite, db: Session, current_user: User) -> Domain:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    hierarchy = lock_domain_hierarchy(db)
    parent = hierarchy.get(data.parent_domain_id) if data.parent_domain_id else None
    # Only the immediate parent's Owner can create a child without platform administration.
    if not policy.can_create_domain(current_user) and (
        parent is None or not policy.can_create_subdomain(parent, current_user)
    ):
        raise HTTPException(
            status_code=403,
            detail="Only admins or the parent domain owner can create data domains",
        )
    validate_domain_owner(data.functional_owner_id, db)
    validate_parent_domain(data.parent_domain_id, None, hierarchy)
    domain = Domain(**data.model_dump())
    db.add(domain)
    db.flush()
    db.add(
        UserDomainResponsibility(
            user_id=domain.functional_owner_id,
            domain_id=domain.id,
            role="data_domain_owner",
            created_by_user_id=current_user.id,
        )
    )
    return commit_domain(domain, db)


def list_domains(
    db: Session, offset: int = 0, limit: int = 100, *, root_only: bool = False
) -> list[Domain]:
    # Discovery can show top-level domains without restricting hierarchy lookups elsewhere.
    statement = select(Domain)
    if root_only:
        statement = statement.where(Domain.parent_domain_id.is_(None))
    statement = statement.order_by(Domain.id).offset(offset).limit(limit)
    return list(db.scalars(statement).all())


def list_managed_domains(
    db: Session, current_user: User, offset: int = 0, limit: int = 100
) -> list[Domain]:
    if not policy.is_admin(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to access this page.",
        )
    return list_domains(db, offset, limit)


def read_domain(domain_id: int, db: Session, current_user: User) -> Domain:
    domain = get_domain_or_404(domain_id, db)
    record_marketplace_view("domain", domain.id, current_user, db)
    return domain


def update_domain(
    domain_id: int, data: DomainWrite, db: Session, current_user: User
) -> Domain:
    # Refresh the moved domain under the same locks used to inspect its whole branch.
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    hierarchy = (
        lock_domain_hierarchy(db)
        if "parent_domain_id" in data.model_fields_set
        else None
    )
    domain = (
        hierarchy.get(domain_id)
        if hierarchy is not None
        else get_domain_or_404(domain_id, db)
    )
    if domain is None:
        raise HTTPException(status_code=404, detail="Domain not found")
    require_domain_access(domain, current_user, db)
    # Managing a child through its parent never authorizes moving it outside that scope.
    if (
        not policy.can_manage_domain(domain, current_user)
        and "parent_domain_id" in data.model_fields_set
        and data.parent_domain_id != domain.parent_domain_id
    ):
        raise HTTPException(
            status_code=403,
            detail="Only admins or the domain owner can change its parent",
        )
    if (
        not policy.can_transfer_data_domain_ownership(current_user)
        and data.functional_owner_id != domain.functional_owner_id
    ):
        raise HTTPException(
            status_code=403, detail="Only admins can transfer functional ownership"
        )
    validate_domain_owner(data.functional_owner_id, db)
    if hierarchy is not None:
        validate_parent_domain(data.parent_domain_id, domain.id, hierarchy)
        domain.parent_domain_id = data.parent_domain_id
    domain.name = data.name
    domain.description = data.description
    owner_changed = domain.functional_owner_id != data.functional_owner_id
    domain.functional_owner_id = data.functional_owner_id
    if owner_changed:
        db.execute(
            delete(UserDomainResponsibility).where(
                UserDomainResponsibility.domain_id == domain.id,
                UserDomainResponsibility.role == "data_domain_owner",
            )
        )
        db.execute(
            delete(UserDomainResponsibility).where(
                UserDomainResponsibility.domain_id == domain.id,
                UserDomainResponsibility.user_id == domain.functional_owner_id,
                UserDomainResponsibility.role.in_(("steward", "lead_data_steward")),
            )
        )
        db.add(
            UserDomainResponsibility(
                user_id=domain.functional_owner_id,
                domain_id=domain.id,
                role="data_domain_owner",
                created_by_user_id=current_user.id,
            )
        )
    if "icon" in data.model_fields_set:
        domain.icon = data.icon
    catalogue.domain_changed(db, [domain.id])
    return commit_domain(domain, db)


def delete_domain(domain_id: int, db: Session, current_user: User) -> None:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    # Keep the parent used for authorization stable until the whole deletion commits.
    hierarchy = lock_domain_hierarchy(db)
    domain = hierarchy.get(domain_id)
    if domain is None:
        raise HTTPException(status_code=404, detail="Domain not found")
    require_domain_access(domain, current_user, db)
    try:
        delete_domain_contents(domain.id, db)
        db.delete(domain)
        db.commit()
    except DatabaseError as exc:
        db.rollback()
        if (
            not isinstance(exc, IntegrityError)
            and sqlstate(exc) not in INVARIANT_CONFLICT_STATES
        ):
            raise
        raise HTTPException(
            status_code=409, detail="Domain could not be deleted"
        ) from None


def _steward_person(
    user: User, current_user: User | None
) -> DomainStewardPersonResponse:
    display_name = " ".join(part for part in (user.firstname, user.lastname) if part)
    return DomainStewardPersonResponse(
        id=user.id,
        display_name=display_name or user.username,
        email=user.email if policy.can_read_user_account(current_user, user.id) else "",
    )


def can_manage_domain_stewards(domain: Domain, db: Session, current_user: User) -> bool:
    return policy.can_manage_domain_stewards(db, domain, current_user)


def _require_steward_management(
    domain: Domain, db: Session, current_user: User
) -> None:
    if not can_manage_domain_stewards(domain, db, current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You cannot manage stewards for this domain",
        )


def list_domain_stewards(
    domain_id: int, db: Session, current_user: User | None
) -> DomainStewardsResponse:
    # Public discovery reuses the roster while withholding all assignment-management authority.
    domain = get_domain_or_404(domain_id, db)
    owner = db.get(User, domain.functional_owner_id)
    if owner is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The domain owner is unavailable",
        )
    assignments = db.execute(
        select(UserDomainResponsibility, User)
        .join(User, User.id == UserDomainResponsibility.user_id)
        .where(
            UserDomainResponsibility.domain_id == domain.id,
            UserDomainResponsibility.role.in_(("steward", "lead_data_steward")),
        )
        .order_by(UserDomainResponsibility.created_at, UserDomainResponsibility.id)
    ).all()
    return DomainStewardsResponse(
        domain_owner=_steward_person(owner, current_user),
        assignments=[
            DomainStewardAssignmentResponse(
                id=assignment.id,
                role=_RESPONSIBILITY_TO_API[assignment.role],
                created_at=assignment.created_at,
                user=_steward_person(user, current_user),
            )
            for assignment, user in assignments
        ],
        permissions=DomainStewardsPermissions(
            can_manage_stewards=current_user is not None
            and can_manage_domain_stewards(domain, db, current_user)
        ),
    )


def search_domain_steward_candidates(
    domain_id: int,
    search: str,
    db: Session,
    current_user: User,
    limit: int = 20,
) -> list[DomainStewardPersonResponse]:
    domain = get_domain_or_404(domain_id, db)
    _require_steward_management(domain, db, current_user)

    query = search.strip()
    statement = select(User).where(
        User.id != domain.functional_owner_id,
        ~select(UserDomainResponsibility.id)
        .where(
            UserDomainResponsibility.domain_id == domain.id,
            UserDomainResponsibility.user_id == User.id,
            UserDomainResponsibility.role.in_(("steward", "lead_data_steward")),
        )
        .exists(),
    )
    if query:
        pattern = f"%{query}%"
        statement = statement.where(
            catalogue_text(func.concat(User.firstname, " ", User.lastname)).ilike(
                pattern
            )
            | (
                (User.firstname == "")
                & (User.lastname == "")
                & User.username.ilike(pattern)
            )
        )
    users = db.scalars(
        statement.order_by(User.firstname, User.lastname, User.id).limit(limit)
    )
    return [_steward_person(user, current_user) for user in users]


def add_domain_steward(
    domain_id: int,
    data: DomainStewardAssignmentCreate,
    db: Session,
    current_user: User,
) -> DomainStewardAssignmentResponse:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    domain = get_domain_or_404(domain_id, db)
    _require_steward_management(domain, db, current_user)
    user = db.get(User, data.user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    if user.id == domain.functional_owner_id:
        raise HTTPException(
            status_code=422, detail="The domain owner cannot be assigned as a steward"
        )
    if (
        db.scalar(
            select(UserDomainResponsibility.id).where(
                UserDomainResponsibility.domain_id == domain.id,
                UserDomainResponsibility.user_id == user.id,
                UserDomainResponsibility.role == _API_TO_RESPONSIBILITY[data.role],
            )
        )
        is not None
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This user is already assigned to the domain",
        )
    assignment = UserDomainResponsibility(
        domain_id=domain.id,
        user_id=user.id,
        role=_API_TO_RESPONSIBILITY[data.role],
        created_by_user_id=current_user.id,
    )
    db.add(assignment)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This user is already assigned to the domain",
        ) from None
    db.refresh(assignment)
    return DomainStewardAssignmentResponse(
        id=assignment.id,
        role=_RESPONSIBILITY_TO_API[assignment.role],
        created_at=assignment.created_at,
        user=_steward_person(user, current_user),
    )


def remove_domain_steward(
    domain_id: int,
    assignment_id: int,
    db: Session,
    current_user: User,
) -> None:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    domain = get_domain_or_404(domain_id, db)
    _require_steward_management(domain, db, current_user)
    assignment = db.scalar(
        select(UserDomainResponsibility).where(
            UserDomainResponsibility.id == assignment_id,
            UserDomainResponsibility.domain_id == domain.id,
            UserDomainResponsibility.role.in_(("steward", "lead_data_steward")),
        )
    )
    if assignment is None:
        raise HTTPException(status_code=404, detail="Steward assignment not found")
    if assignment.user_id == domain.functional_owner_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The domain owner cannot be removed as a steward",
        )
    db.delete(assignment)
    commit_deletion(db, "Steward assignment could not be removed")
