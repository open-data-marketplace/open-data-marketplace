from datetime import UTC, datetime
from typing import Literal

from fastapi import (
    HTTPException,
    status,
)
from sqlalchemy import (
    cast,
    delete,
    false,
    func,
    literal,
    or_,
    select,
    true,
    union_all,
    update,
)
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.application_domains.custodian_service import (
    user_responsibilities as application_domain_responsibilities,
)
from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import (
    APPLICATION_OWNER_LABEL,
    ASSET_METADATA_ROLES,
    TechnicalResponsibilityRole,
    UserApplicationDomainResponsibility,
)
from app.application_domains.responsibility import (
    ROLE_LABELS as TECHNICAL_ROLE_LABELS,
)
from app.assets.model import Asset, AssetType
from app.audit.security import record_security_event
from app.audit.service import set_audit_actor
from app.authorization import policy
from app.business_terms.models.term import BusinessTerm
from app.core.config import registration_enabled
from app.core.database.expressions import catalogue_text, escape_like_literal
from app.core.database.transactions import commit_deletion
from app.core.database.types import String
from app.core.security import hash_password, read_session_claims, verify_login_password
from app.data_issues.model import DataIssue
from app.data_products.model import DataProduct, DataProductAsset
from app.discovery.visibility import PublicVisibility
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.glossaries.repository import public_visibility_clause, visibility_clause
from app.source_systems.model import SourceSystem
from app.use_cases.model import UseCase
from app.users.domain_responsibility import (
    ROLE_DESCRIPTIONS,
    ROLE_LABELS,
    UserDomainResponsibility,
)
from app.users.model import User
from app.users.oidc_settings import auth_settings
from app.users.roles import PLATFORM_ROLE_LABELS, PlatformRole
from app.users.schemas import (
    DBModel,
    LoginRequest,
    ManagedTechnicalResponsibility,
    ManagedUserPage,
    ManagedUserResponse,
    PreviewCollection,
    RegisterRequest,
    UserBusinessTermSummary,
    UserDataAssetSummary,
    UserDataProductSummary,
    UserDetailResponse,
    UserDomainReference,
    UserGlossarySummary,
    UserIdentity,
    UserOwnedEntityCollection,
    UserOwnedEntityPage,
    UserOwnedEntitySummary,
    UserOwnerOption,
    UserOwnerOptionsPage,
    UserProfileDetail,
    UserResponse,
    UserResponsibilityDetail,
    UserSourceSystemSummary,
    UserUpdate,
    UserUseCaseSummary,
)


def revoke_sessions(cookie: str | None, db: Session) -> None:
    # Repeated or expired sign-outs must not invalidate a later successful login.
    claims = read_session_claims(cookie) if cookie else None
    if claims is None:
        return
    actor = db.get(User, claims.user_id)
    if actor is None:
        # A removed account has no sessions left to revoke; the browser can still discard its cookie.
        return
    set_audit_actor(db, actor)
    try:
        db.execute(
            update(User)
            .where(
                User.id == claims.user_id,
                User.session_version == claims.session_version,
            )
            .values(session_version=User.session_version + 1)
        )
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=503, detail="Unable to sign out; try again"
        ) from None


def require_local_auth() -> None:
    # OIDC-only deployments delegate credential creation and recovery to the identity provider.
    if auth_settings().auth_mode == "oidc":
        raise HTTPException(403, "Local authentication is disabled")


def register(data: RegisterRequest, db: Session) -> User:
    # Reject direct registration requests before checking or writing any account data.
    require_local_auth()
    if not registration_enabled():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Registration is disabled",
        )
    username_taken = HTTPException(
        status_code=status.HTTP_409_CONFLICT, detail="Username is already taken"
    )
    if db.scalar(select(User.id).where(User.username == data.username)) is not None:
        raise username_taken
    user = User(
        username=data.username,
        firstname=data.firstname,
        lastname=data.lastname,
        password=hash_password(data.password),
        email=data.email,
    )
    user.last_login_at = datetime.now(UTC).replace(tzinfo=None)
    set_audit_actor(db, user)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise username_taken from None
    db.refresh(user)
    return user


def login(data: LoginRequest, db: Session) -> User:
    # Apply deployment policy even when authentication is called outside the HTTP router.
    require_local_auth()
    user = db.scalar(select(User).where(User.username == data.username))
    # Only enabled local accounts can use their saved hash.
    eligible_hash = (
        user.password
        if user is not None and not user.is_disabled and user.identity_provider is None
        else None
    )
    verified = verify_login_password(data.password, eligible_hash)
    if user is None or not verified:
        # The attempted account is a subject only when it exists; no verified actor is named.
        record_security_event(
            "authenticate",
            "invalid_credentials",
            outcome="failure",
            subject=("user", str(user.id)) if user is not None else None,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )
    # Record only a verified local sign-in; failed attempts leave account history unchanged.
    set_audit_actor(db, user)
    user.last_login_at = datetime.now(UTC).replace(tzinfo=None)
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to complete sign in. Please try again.",
        ) from None
    db.refresh(user)
    return user


def create_user(user_data: DBModel, db: Session, current_user: User) -> User:
    # Only administrators can create accounts through the user directory.
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    policy.require_admin(current_user, "Only admins can create users")
    require_local_auth()
    user = User(
        username=user_data.username,
        firstname=user_data.firstname,
        lastname=user_data.lastname,
        password=hash_password(user_data.password),
        email=user_data.email,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        # The unique username constraint also protects concurrent account creation.
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Username is already taken"
        ) from None
    db.refresh(user)
    return user


def list_users(db: Session, *, offset: int = 0, limit: int = 25) -> list[UserIdentity]:
    # The shared directory and referenced lookups use the same display-only projection.
    if offset < 0 or not 1 <= limit <= 100:
        raise HTTPException(422, "Invalid user pagination")
    rows = db.execute(
        select(User.id, User.username, User.firstname, User.lastname)
        .order_by(User.id)
        .offset(offset)
        .limit(limit)
    ).mappings()
    return [UserIdentity.model_validate(row) for row in rows]


def get_user_identities(db: Session, ids: list[int]) -> list[UserIdentity]:
    # Load display fields only for the people referenced by the requesting screen.
    if not 1 <= len(ids) <= 100 or any(identifier <= 0 for identifier in ids):
        raise HTTPException(422, "Provide between 1 and 100 positive user IDs")
    rows = db.execute(
        select(User.id, User.username, User.firstname, User.lastname)
        .where(User.id.in_(set(ids)))
        .order_by(User.id)
    ).mappings()
    return [UserIdentity.model_validate(row) for row in rows]


def search_user_owner_options(
    db: Session, *, search: str, limit: int, active: bool
) -> UserOwnerOptionsPage:
    # Keep existing ownership visible, but offer enabled accounts for new assignments.
    term = search.strip()
    conditions: list[ColumnElement[bool]] = [User.is_disabled.is_(not active)]
    if term:
        pattern = f"%{term}%"
        conditions.append(
            or_(
                User.firstname.ilike(pattern),
                User.lastname.ilike(pattern),
                catalogue_text(func.concat(User.firstname, " ", User.lastname)).ilike(
                    pattern
                ),
                User.username.ilike(pattern),
            )
        )
    total = db.scalar(select(func.count()).select_from(User).where(*conditions)) or 0
    users = db.execute(
        select(User.id, User.firstname, User.lastname, User.username)
        .where(*conditions)
        .order_by(User.firstname, User.lastname, User.id)
        .limit(limit)
    ).all()
    return UserOwnerOptionsPage(
        items=[
            UserOwnerOption(
                id=user.id,
                display_name=" ".join(
                    part
                    for part in (user.firstname.strip(), user.lastname.strip())
                    if part
                )
                or user.username,
                email="",
            )
            for user in users
        ],
        total=total,
    )


def _technical_directory_assignments(user_ids: list[int] | None = None):
    # Read canonical ownership from domain/source records; legacy ownership rows cannot grant it.
    technical = (
        select(
            UserApplicationDomainResponsibility.user_id.label("user_id"),
            cast(UserApplicationDomainResponsibility.role, String).label("role"),
            ApplicationDomain.id.label("scope_id"),
            ApplicationDomain.name.label("scope_name"),
        )
        .join(
            ApplicationDomain,
            UserApplicationDomainResponsibility.application_domain_id
            == ApplicationDomain.id,
        )
        .where(UserApplicationDomainResponsibility.role.in_(ASSET_METADATA_ROLES))
    )
    domain_owners = select(
        ApplicationDomain.application_domain_owner_id.label("user_id"),
        literal("application_domain_owner").label("role"),
        ApplicationDomain.id.label("scope_id"),
        ApplicationDomain.name.label("scope_name"),
    )
    application_owners = select(
        SourceSystem.application_owner_id.label("user_id"),
        literal("application_owner").label("role"),
        SourceSystem.id.label("scope_id"),
        SourceSystem.name.label("scope_name"),
    ).where(SourceSystem.application_owner_id.is_not(None))
    if user_ids is not None:
        technical = technical.where(
            UserApplicationDomainResponsibility.user_id.in_(user_ids)
        )
        domain_owners = domain_owners.where(
            ApplicationDomain.application_domain_owner_id.in_(user_ids)
        )
        application_owners = application_owners.where(
            SourceSystem.application_owner_id.in_(user_ids)
        )
    return union_all(technical, domain_owners, application_owners).subquery()


def list_managed_users(
    db: Session,
    current_user: User,
    *,
    offset: int = 0,
    limit: int = 25,
    search: str = "",
    role: PlatformRole | None = None,
    domain_id: int | None = None,
    technical_role: TechnicalResponsibilityRole | None = None,
    account_status: Literal["active", "disabled"] | None = None,
) -> ManagedUserPage:
    # Authorize before counting or loading any administrator directory metadata.
    if not policy.is_admin(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admins can manage users",
        )
    if offset < 0 or not 1 <= limit <= 100:
        raise HTTPException(422, "Invalid user pagination")
    conditions: list[ColumnElement[bool]] = []
    if role is not None:
        conditions.append(User.role == role)
    if technical_role is not None:
        assignments = _technical_directory_assignments()
        conditions.append(
            User.id.in_(
                select(assignments.c.user_id).where(
                    assignments.c.role == technical_role
                )
            )
        )
    if account_status is not None:
        conditions.append(User.is_disabled.is_(account_status == "disabled"))
    if domain_id is not None:
        # Domain owners and assigned responsibility holders both belong in the domain filter.
        conditions.append(
            or_(
                User.domain_responsibilities.any(
                    UserDomainResponsibility.domain_id == domain_id
                ),
                select(Domain.id)
                .where(Domain.functional_owner_id == User.id, Domain.id == domain_id)
                .exists(),
            )
        )
    term = search.strip()
    if term:
        # Search literal text across the whole directory, including domain and platform-role labels.
        escaped = escape_like_literal(term)
        pattern = f"%{escaped}%"
        role_matches = [
            key
            for key, label in PLATFORM_ROLE_LABELS.items()
            if term.casefold() in label.casefold()
        ]
        assignments = _technical_directory_assignments()
        technical_labels = {
            **TECHNICAL_ROLE_LABELS,
            "application_owner": APPLICATION_OWNER_LABEL,
        }
        technical_matches = [
            key
            for key, label in technical_labels.items()
            if term.casefold() in label.casefold()
        ]
        conditions.append(
            or_(
                *(
                    column.ilike(pattern, escape="\\")
                    for column in (
                        User.username,
                        User.firstname,
                        User.lastname,
                        User.email,
                        cast(User.role, String),
                    )
                ),
                catalogue_text(func.concat(User.firstname, " ", User.lastname)).ilike(
                    pattern, escape="\\"
                ),
                User.role.in_(role_matches),
                User.id.in_(
                    select(assignments.c.user_id).where(
                        or_(
                            assignments.c.role.in_(technical_matches),
                            assignments.c.scope_name.ilike(pattern, escape="\\"),
                        )
                    )
                ),
                User.domain_responsibilities.any(
                    UserDomainResponsibility.domain.has(
                        Domain.name.ilike(pattern, escape="\\")
                    )
                ),
                select(Domain.id)
                .where(
                    Domain.functional_owner_id == User.id,
                    Domain.name.ilike(pattern, escape="\\"),
                )
                .exists(),
            )
        )
    # EXISTS filters avoid duplicate users when someone holds several responsibilities.
    total = db.scalar(select(func.count(User.id)).where(*conditions)) or 0
    # Unfiltered pages already have the overall count; avoid scanning the directory twice.
    catalogue_total = (
        (db.scalar(select(func.count(User.id))) or 0) if conditions else total
    )
    users = db.scalars(
        select(User).where(*conditions).order_by(User.id).offset(offset).limit(limit)
    ).all()
    user_ids = [user.id for user in users]
    # Count current ownership on the directory page without loading individual Products.
    owned_data_product_counts = (
        dict(
            db.execute(
                select(DataProduct.data_product_owner_id, func.count(DataProduct.id))
                .where(DataProduct.data_product_owner_id.in_(user_ids))
                .group_by(DataProduct.data_product_owner_id)
            ).all()
        )
        if user_ids
        else {}
    )
    # Admins can read every Issue; count confirmed ownership only for this directory page.
    issue_counts = (
        dict(
            db.execute(
                select(DataIssue.owner_id, func.count(DataIssue.id))
                .where(
                    DataIssue.owner_id.in_(user_ids),
                    DataIssue.status != "CLOSED",
                )
                .group_by(DataIssue.owner_id)
            ).all()
        )
        if users
        else {}
    )
    # Load technical assignments for the selected page in one query.
    technical_responsibilities: dict[int, list[ManagedTechnicalResponsibility]] = {}
    if users:
        assignments = _technical_directory_assignments(user_ids)
        labels = {**TECHNICAL_ROLE_LABELS, "application_owner": APPLICATION_OWNER_LABEL}
        for user_id, assignment_role, scope_id, scope_name in db.execute(
            select(assignments).order_by(
                assignments.c.role, assignments.c.scope_name, assignments.c.scope_id
            )
        ):
            technical_responsibilities.setdefault(user_id, []).append(
                ManagedTechnicalResponsibility(
                    role=assignment_role,
                    role_label=labels[assignment_role],
                    scope_id=scope_id,
                    scope_name=scope_name,
                )
            )
    return ManagedUserPage(
        items=[
            ManagedUserResponse(
                **UserResponse.model_validate(user).model_dump(),
                open_issue_count=issue_counts.get(user.id, 0),
                owned_data_product_count=owned_data_product_counts.get(user.id, 0),
                technical_responsibilities=technical_responsibilities.get(user.id, []),
            )
            for user in users
        ],
        total=total,
        catalogue_total=catalogue_total,
        offset=offset,
        limit=limit,
    )


def get_user(user_id: int, db: Session) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )
    return user


class OwnershipScope:
    """Which owned records a reader may see; anonymous readers get only approved public records."""

    def __init__(self, current_user: User | None) -> None:
        if current_user is None:
            self.data_domain = PublicVisibility().clause("domain")
            self.glossary: ColumnElement[bool] = public_visibility_clause(Glossary)
            self.business_term: ColumnElement[bool] = BusinessTerm.archived.is_(
                False
            ) & BusinessTerm.published_revision_id.is_not(None)
            self.data_product: ColumnElement[bool] = DataProduct.status == "published"
            self.asset: ColumnElement[bool] = Asset.status == "active"
            # Source system configuration has no public approval mechanism.
            self.source_system: ColumnElement[bool] = false()
        else:
            self.data_domain = true()
            clause = visibility_clause(current_user)
            self.glossary = clause if clause is not None else true()
            self.business_term = self.data_product = true()
            self.asset = self.source_system = true()

    @classmethod
    def for_reader(cls, current_user: User | None) -> "OwnershipScope":
        return cls(current_user)


def read_user_details(
    user_id: int, db: Session, current_user: User | None, preview_limit: int = 5
) -> UserDetailResponse:
    # Profiles and bounded ownership previews are shared catalogue content; account secrets are not projected.
    scope = OwnershipScope.for_reader(current_user)
    user = db.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )

    can_read_account = policy.can_read_user_account(current_user, user.id)
    profile = UserProfileDetail(
        id=user.id,
        username=user.username,
        display_name=" ".join(
            part for part in (user.firstname.strip(), user.lastname.strip()) if part
        ),
        firstname=user.firstname,
        lastname=user.lastname,
        email=user.email if can_read_account else None,
        role=user.role if can_read_account else None,
        is_disabled=user.is_disabled if can_read_account else None,
        last_login_at=user.last_login_at if can_read_account else None,
        updated_at=user.updated_at if can_read_account else None,
    )
    # Apply catalogue visibility in SQL so neither assignments nor their totals expose hidden Domains.
    responsibility_rows = db.execute(
        select(UserDomainResponsibility, Domain.id, Domain.name)
        .join(Domain, Domain.id == UserDomainResponsibility.domain_id)
        .where(UserDomainResponsibility.user_id == user_id, scope.data_domain)
        .order_by(
            Domain.name,
            UserDomainResponsibility.role,
            UserDomainResponsibility.id,
        )
    ).all()
    responsibilities = [
        UserResponsibilityDetail(
            id=assignment.id,
            role=assignment.role,
            role_label=ROLE_LABELS[assignment.role],
            description=ROLE_DESCRIPTIONS[assignment.role],
            domain=UserDomainReference(id=domain_id, name=domain_name),
        )
        for assignment, domain_id, domain_name in responsibility_rows
    ]

    data_product_total = (
        db.scalar(
            select(func.count(DataProduct.id)).where(
                DataProduct.data_product_owner_id == user_id, scope.data_product
            )
        )
        or 0
    )
    data_product_rows = db.execute(
        select(DataProduct, Domain.id, Domain.name)
        .join(Domain, Domain.id == DataProduct.domain_id)
        .where(DataProduct.data_product_owner_id == user_id, scope.data_product)
        .order_by(DataProduct.name, DataProduct.id)
        .limit(preview_limit)
    ).all()

    use_case_total = (
        db.scalar(
            select(func.count(UseCase.id)).where(UseCase.use_case_owner_id == user_id)
        )
        or 0
    )
    use_case_rows = db.execute(
        select(UseCase, Domain.id, Domain.name)
        .join(Domain, Domain.id == UseCase.domain_id)
        .where(UseCase.use_case_owner_id == user_id)
        .order_by(UseCase.name, UseCase.id)
        .limit(preview_limit)
    ).all()

    data_asset_total = (
        db.scalar(
            select(func.count(func.distinct(Asset.id))).where(
                Asset.data_owner_id == user_id, scope.asset
            )
        )
        or 0
    )
    # A shared Asset appears once in ownership previews, with its first readable major as legacy context.
    representative_product = (
        select(func.min(DataProductAsset.data_product_id))
        .join(DataProduct)
        .where(DataProductAsset.asset_id == Asset.id, scope.data_product)
        .correlate(Asset)
        .scalar_subquery()
    )
    data_asset_rows = db.execute(
        select(
            Asset,
            AssetType.name,
            DataProduct.id,
            DataProduct.name,
            Domain.id,
            Domain.name,
            SourceSystem.id,
            SourceSystem.name,
        )
        .join(AssetType, AssetType.id == Asset.asset_type_id)
        .outerjoin(
            DataProductAsset,
            (DataProductAsset.asset_id == Asset.id)
            & (DataProductAsset.data_product_id == representative_product),
        )
        .outerjoin(DataProduct, DataProduct.id == DataProductAsset.data_product_id)
        .outerjoin(Domain, Domain.id == DataProduct.domain_id)
        .outerjoin(
            SourceSystem,
            (SourceSystem.id == Asset.source_system_id) & scope.source_system,
        )
        .where(Asset.data_owner_id == user_id, scope.asset)
        .order_by(Asset.name, Asset.id)
        .limit(preview_limit)
    ).all()

    # Ownership previews and totals must honour the viewer's private-glossary access.
    visible_glossaries = scope.glossary
    glossary_total = (
        db.scalar(
            select(func.count(Glossary.id)).where(
                Glossary.glossary_owner_id == user_id, visible_glossaries
            )
        )
        or 0
    )
    glossary_rows = db.execute(
        select(Glossary, Domain.id, Domain.name)
        .join(Domain, Domain.id == Glossary.domain_id)
        .where(Glossary.glossary_owner_id == user_id, visible_glossaries)
        .order_by(Glossary.name, Glossary.id)
        .limit(preview_limit)
    ).all()

    business_term_total = (
        db.scalar(
            select(func.count(func.distinct(BusinessTerm.id)))
            .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
            .where(
                BusinessTerm.business_term_owner_id == user_id,
                scope.business_term,
                visible_glossaries,
            )
        )
        or 0
    )
    business_term_rows = db.execute(
        select(BusinessTerm, Glossary.id, Glossary.name, Domain.id, Domain.name)
        .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
        .join(Domain, Domain.id == Glossary.domain_id)
        .where(
            BusinessTerm.business_term_owner_id == user_id,
            scope.business_term,
            visible_glossaries,
        )
        .order_by(BusinessTerm.name, BusinessTerm.id)
        .limit(preview_limit)
    ).all()

    source_system_total = (
        db.scalar(
            select(func.count(SourceSystem.id)).where(
                SourceSystem.application_owner_id == user_id, scope.source_system
            )
        )
        or 0
    )
    source_system_rows = (
        db.execute(
            select(SourceSystem)
            .where(SourceSystem.application_owner_id == user_id, scope.source_system)
            .order_by(SourceSystem.name, SourceSystem.id)
            .limit(preview_limit)
        )
        .scalars()
        .all()
    )

    return UserDetailResponse(
        application_domain_responsibilities=application_domain_responsibilities(
            user_id, db
        ),
        user=profile,
        roles_and_responsibilities=PreviewCollection(
            items=responsibilities, total=len(responsibilities)
        ),
        data_products=PreviewCollection(
            items=[
                UserDataProductSummary(
                    id=product.id,
                    name=product.name,
                    domain=UserDomainReference(id=domain_id, name=domain_name),
                    type=product.type,
                    status=product.status,
                    last_updated=product.last_updated,
                )
                for product, domain_id, domain_name in data_product_rows
            ],
            total=data_product_total,
        ),
        use_cases=PreviewCollection(
            items=[
                UserUseCaseSummary(
                    id=use_case.id,
                    name=use_case.name,
                    ownership_role="owner",
                    domain=UserDomainReference(id=domain_id, name=domain_name),
                    status=use_case.status,
                    updated_at=use_case.updated_at,
                )
                for use_case, domain_id, domain_name in use_case_rows
            ],
            total=use_case_total,
        ),
        data_assets=PreviewCollection(
            items=[
                UserDataAssetSummary(
                    id=asset.id,
                    name=asset.name,
                    display_name=asset.display_name,
                    asset_type_id=asset.asset_type_id,
                    asset_type_name=asset_type_name,
                    domain=(
                        UserDomainReference(id=domain_id, name=domain_name)
                        if domain_id is not None and domain_name is not None
                        else None
                    ),
                    data_product_id=data_product_id,
                    data_product_name=data_product_name,
                    source_system_id=source_system_id,
                    source_system_name=source_system_name,
                    status=asset.status,
                    updated_at=asset.updated_at,
                )
                for (
                    asset,
                    asset_type_name,
                    data_product_id,
                    data_product_name,
                    domain_id,
                    domain_name,
                    source_system_id,
                    source_system_name,
                ) in data_asset_rows
            ],
            total=data_asset_total,
        ),
        glossaries=PreviewCollection(
            items=[
                UserGlossarySummary(
                    id=glossary.id,
                    name=glossary.name,
                    domain=UserDomainReference(id=domain_id, name=domain_name),
                    status=glossary.status,
                )
                for glossary, domain_id, domain_name in glossary_rows
            ],
            total=glossary_total,
        ),
        business_terms=PreviewCollection(
            items=[
                UserBusinessTermSummary(
                    id=term.id,
                    name=term.name,
                    status=term.status,
                    archived=term.archived,
                    glossary_id=glossary_id,
                    glossary_name=glossary_name,
                    domain=UserDomainReference(id=domain_id, name=domain_name),
                    updated_at=term.updated_at,
                )
                for (
                    term,
                    glossary_id,
                    glossary_name,
                    domain_id,
                    domain_name,
                ) in business_term_rows
            ],
            total=business_term_total,
        ),
        source_systems=PreviewCollection(
            items=[
                UserSourceSystemSummary(
                    id=system.id,
                    name=system.name,
                    source_type=system.source_type,
                    is_active=system.is_active,
                    ownership_role="application_owner",
                    updated_at=system.updated_at,
                )
                for system in source_system_rows
            ],
            total=source_system_total,
        ),
    )


def read_user_owned_entities(
    user_id: int,
    db: Session,
    current_user: User | None,
    *,
    collection: UserOwnedEntityCollection,
    offset: int,
    limit: int,
) -> UserOwnedEntityPage:
    get_user(user_id, db)
    # Paginated ownership pages apply the same privacy filter to their count and rows.
    scope = OwnershipScope.for_reader(current_user)
    visible_glossaries = scope.glossary

    if collection == "data-products":
        statement = (
            select(
                DataProduct.id,
                DataProduct.name,
                DataProduct.type,
                DataProduct.status,
                Domain.name,
                DataProduct.last_updated,
            )
            .join(Domain, Domain.id == DataProduct.domain_id)
            .where(DataProduct.data_product_owner_id == user_id, scope.data_product)
            .order_by(DataProduct.name, DataProduct.id)
        )
        total = (
            db.scalar(
                select(func.count(DataProduct.id)).where(
                    DataProduct.data_product_owner_id == user_id, scope.data_product
                )
            )
            or 0
        )
        rows = db.execute(statement.offset(offset).limit(limit)).all()
        items = [
            UserOwnedEntitySummary(
                id=entity_id,
                name=name,
                category=category,
                status=status,
                context=domain_name,
                updated_at=updated_at,
                archived=None,
            )
            for entity_id, name, category, status, domain_name, updated_at in rows
        ]
    elif collection == "use-cases":
        statement = (
            select(
                UseCase.id,
                UseCase.name,
                UseCase.status,
                Domain.name,
                UseCase.updated_at,
            )
            .join(Domain, Domain.id == UseCase.domain_id)
            .where(UseCase.use_case_owner_id == user_id)
            .order_by(UseCase.name, UseCase.id)
        )
        total = (
            db.scalar(
                select(func.count(UseCase.id)).where(
                    UseCase.use_case_owner_id == user_id
                )
            )
            or 0
        )
        rows = db.execute(statement.offset(offset).limit(limit)).all()
        items = [
            UserOwnedEntitySummary(
                id=entity_id,
                name=name,
                category="Owner",
                status=status,
                context=domain_name,
                updated_at=updated_at,
                archived=None,
            )
            for entity_id, name, status, domain_name, updated_at in rows
        ]
    elif collection == "data-assets":
        statement = (
            select(
                Asset.id,
                Asset.display_name,
                Asset.name,
                AssetType.name,
                Asset.status,
                SourceSystem.name,
                Asset.updated_at,
            )
            .join(AssetType, AssetType.id == Asset.asset_type_id)
            .outerjoin(
                SourceSystem,
                (SourceSystem.id == Asset.source_system_id) & scope.source_system,
            )
            .where(Asset.data_owner_id == user_id, scope.asset)
            .order_by(Asset.name, Asset.id)
        )
        total = (
            db.scalar(
                select(func.count(func.distinct(Asset.id))).where(
                    Asset.data_owner_id == user_id, scope.asset
                )
            )
            or 0
        )
        rows = db.execute(statement.offset(offset).limit(limit)).all()
        items = [
            UserOwnedEntitySummary(
                id=entity_id,
                name=display_name or name,
                category=asset_type,
                status=status,
                context=source_system_name,
                updated_at=updated_at,
                archived=None,
            )
            for (
                entity_id,
                display_name,
                name,
                asset_type,
                status,
                source_system_name,
                updated_at,
            ) in rows
        ]
    elif collection == "glossaries":
        statement = (
            select(Glossary.id, Glossary.name, Glossary.status, Domain.name)
            .join(Domain, Domain.id == Glossary.domain_id)
            .where(Glossary.glossary_owner_id == user_id, visible_glossaries)
            .order_by(Glossary.name, Glossary.id)
        )
        total = (
            db.scalar(
                select(func.count(Glossary.id)).where(
                    Glossary.glossary_owner_id == user_id, visible_glossaries
                )
            )
            or 0
        )
        rows = db.execute(statement.offset(offset).limit(limit)).all()
        items = [
            UserOwnedEntitySummary(
                id=entity_id,
                name=name,
                category=None,
                status=status,
                context=domain_name,
                updated_at=None,
                archived=None,
            )
            for entity_id, name, status, domain_name in rows
        ]
    elif collection == "business-terms":
        statement = (
            select(
                BusinessTerm.id,
                BusinessTerm.name,
                BusinessTerm.status,
                BusinessTerm.archived,
                Glossary.name,
                BusinessTerm.updated_at,
            )
            .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
            .where(
                BusinessTerm.business_term_owner_id == user_id,
                scope.business_term,
                visible_glossaries,
            )
            .order_by(BusinessTerm.name, BusinessTerm.id)
        )
        total = (
            db.scalar(
                select(func.count(func.distinct(BusinessTerm.id)))
                .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
                .where(
                    BusinessTerm.business_term_owner_id == user_id,
                    scope.business_term,
                    visible_glossaries,
                )
            )
            or 0
        )
        rows = db.execute(statement.offset(offset).limit(limit)).all()
        items = [
            UserOwnedEntitySummary(
                id=entity_id,
                name=name,
                category=None,
                status=status,
                context=glossary_name,
                updated_at=updated_at,
                archived=archived,
            )
            for (
                entity_id,
                name,
                status,
                archived,
                glossary_name,
                updated_at,
            ) in rows
        ]
    else:
        statement = (
            select(
                SourceSystem.id,
                SourceSystem.name,
                SourceSystem.source_type,
                SourceSystem.is_active,
                SourceSystem.updated_at,
            )
            .where(SourceSystem.application_owner_id == user_id, scope.source_system)
            .order_by(SourceSystem.name, SourceSystem.id)
        )
        total = (
            db.scalar(
                select(func.count(SourceSystem.id)).where(
                    SourceSystem.application_owner_id == user_id, scope.source_system
                )
            )
            or 0
        )
        rows = db.execute(statement.offset(offset).limit(limit)).all()
        items = [
            UserOwnedEntitySummary(
                id=entity_id,
                name=name,
                category=source_type,
                status="active" if is_active else "inactive",
                context=None,
                updated_at=updated_at,
                archived=None,
            )
            for entity_id, name, source_type, is_active, updated_at in rows
        ]

    return UserOwnedEntityPage(
        collection=collection,
        items=items,
        total=total,
        offset=offset,
        limit=limit,
    )


def _lock_enabled_administrators(
    db: Session, current_user: User, *, require_administrator: bool = True
) -> set[int]:
    # All access changes lock administrators in the same order, before individual targets.
    # Locking reads see committed changes after waiting, unlike MySQL snapshot reads.
    identifiers = set(
        db.scalars(
            select(User.id)
            .where(User.role == "admin", User.is_disabled.is_(False))
            .order_by(User.id)
            .with_for_update()
        ).all()
    )
    if require_administrator and current_user.id not in identifiers:
        # Queued requests lose authority if another administrator removed their access.
        db.rollback()
        raise HTTPException(403, "An enabled administrator is required")
    return identifiers


def _preserve_enabled_administrator(
    user: User, enabled_ids: set[int], *, role: str, is_disabled: bool, db: Session
) -> None:
    # Check the final account state before changing profiles, ownership or sessions.
    if enabled_ids == {user.id} and (role != "admin" or is_disabled):
        db.rollback()
        raise HTTPException(
            409,
            "At least one enabled administrator must remain. "
            "Enable or appoint another administrator before removing this access.",
        )


def update_user(
    user_id: int, user_data: UserUpdate, db: Session, current_user: User
) -> User:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    if current_user.id != user_id and not policy.is_admin(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="You cannot edit this user"
        )
    status_requested = "is_disabled" in user_data.model_fields_set
    if status_requested and not policy.is_admin(current_user):
        raise HTTPException(403, "Only admins can change account status")
    # Password and access changes share lock order; refresh the locked credential before proof checks.
    password_requested = user_data.password is not None
    if password_requested:
        # Reject the entire update before locks or writes; ordinary profile and role edits remain available.
        require_local_auth()
    access_requested = (
        status_requested or user_data.role is not None or password_requested
    )
    enabled_ids = (
        _lock_enabled_administrators(
            db, current_user, require_administrator=policy.is_admin(current_user)
        )
        if access_requested
        else None
    )
    user = (
        db.get(User, user_id, with_for_update=True, populate_existing=True)
        if enabled_ids is not None
        else db.get(User, user_id)
    )
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )
    is_admin = policy.is_admin(current_user)
    if password_requested:
        # Enabled administrators can recover local accounts without knowing their password.
        if user.identity_provider is not None:
            raise HTTPException(403, "Change SSO passwords with the identity provider")
        # Only a currently enabled administrator can skip the account owner credential check.
        can_reset_password = (
            is_admin and enabled_ids is not None and current_user.id in enabled_ids
        )
        if not can_reset_password and (
            user.is_disabled
            or not user_data.current_password
            or not verify_login_password(user_data.current_password, user.password)
        ):
            raise HTTPException(
                403, "Your current password is required and must be correct"
            )
    if user_data.role is not None and user_data.role != user.role and not is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admins can change user roles",
        )
    if user.id == current_user.id and user_data.is_disabled is True:
        raise HTTPException(409, "You cannot disable your own account")
    if enabled_ids is not None:
        _preserve_enabled_administrator(
            user,
            enabled_ids,
            role=user_data.role if user_data.role is not None else user.role,
            is_disabled=(
                user_data.is_disabled
                if user_data.is_disabled is not None
                else user.is_disabled
            ),
            db=db,
        )
    assignments_requested = "roles_and_responsibilities" in user_data.model_fields_set
    responsibilities = user_data.roles_and_responsibilities
    if assignments_requested and not is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admins can manage domain responsibilities",
        )
    if assignments_requested and responsibilities is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Domain responsibilities must be a list",
        )

    responsibility_keys: set[tuple[int, str]] = set()
    domains_by_id: dict[int, Domain] = {}
    if responsibilities is not None:
        for responsibility in responsibilities:
            key = (responsibility.domain_id, responsibility.role)
            if key in responsibility_keys:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This domain responsibility is already assigned",
                )
            responsibility_keys.add(key)
            domain = domains_by_id.get(responsibility.domain_id)
            if domain is None:
                domain = db.get(Domain, responsibility.domain_id)
                if domain is None:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                        detail="Domain must be an existing domain",
                    )
                domains_by_id[responsibility.domain_id] = domain
        roles_by_domain: dict[int, set[str]] = {}
        for domain_id, role in responsibility_keys:
            roles_by_domain.setdefault(domain_id, set()).add(role)
        if any(
            "data_domain_owner" in roles
            and roles.intersection({"steward", "lead_data_steward"})
            for roles in roles_by_domain.values()
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The domain owner cannot also be assigned as a steward",
            )

    existing_assignments: list[UserDomainResponsibility] = []
    if assignments_requested:
        existing_assignments = list(
            db.scalars(
                select(UserDomainResponsibility).where(
                    UserDomainResponsibility.user_id == user.id
                )
            ).all()
        )
        for assignment in existing_assignments:
            key = (assignment.domain_id, assignment.role)
            if (
                assignment.role == "data_domain_owner"
                and key not in responsibility_keys
            ):
                domain = db.get(Domain, assignment.domain_id)
                if domain is not None and domain.functional_owner_id == user.id:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=(
                            "Transfer domain ownership before removing the "
                            "Data Domain Owner responsibility"
                        ),
                    )

    user.username = user_data.username
    if user_data.firstname is not None:
        user.firstname = user_data.firstname
    if user_data.lastname is not None:
        user.lastname = user_data.lastname
    if user_data.password is not None:
        user.password = hash_password(user_data.password)
    user.email = user_data.email
    if user_data.role is not None:
        user.role = user_data.role
    if assignments_requested and responsibilities is not None:
        existing_keys = {
            (assignment.domain_id, assignment.role)
            for assignment in existing_assignments
        }
        for domain_id, role in responsibility_keys - existing_keys:
            if role == "data_domain_owner":
                domains_by_id[domain_id].functional_owner_id = user.id
                db.execute(
                    delete(UserDomainResponsibility).where(
                        UserDomainResponsibility.domain_id == domain_id,
                        UserDomainResponsibility.role == "data_domain_owner",
                    )
                )
            db.add(
                UserDomainResponsibility(
                    user_id=user.id,
                    domain_id=domain_id,
                    role=role,
                    created_by_user_id=current_user.id,
                )
            )
        for assignment in existing_assignments:
            if (assignment.domain_id, assignment.role) not in responsibility_keys:
                db.delete(assignment)
    try:
        if user_data.is_disabled is not None:
            _apply_account_status(user, user_data.is_disabled, db)
        if user_data.password is not None:
            # Increment in SQL so concurrent password changes cannot lose a revocation.
            db.execute(
                update(User)
                .where(User.id == user.id)
                .values(session_version=User.session_version + 1)
            )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="User details or domain responsibilities conflict with existing data",
        ) from None
    db.refresh(user)
    return user


def _apply_account_status(user: User, is_disabled: bool, db: Session) -> None:
    # Every actual status transition revokes old cookies, including after re-enabling.
    if user.is_disabled == is_disabled:
        return
    user.is_disabled = is_disabled
    db.execute(
        update(User)
        .where(User.id == user.id)
        .values(session_version=User.session_version + 1)
    )


def set_account_status(
    user_id: int, is_disabled: bool, db: Session, current_user: User
) -> User:
    # Administrators can suspend access without changing ownership or other profile fields.
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    policy.require_admin(current_user, "Only admins can change account status")
    enabled_ids = _lock_enabled_administrators(db, current_user)
    user = db.get(User, user_id, with_for_update=True, populate_existing=True)
    if user is None:
        raise HTTPException(404, "User not found")
    if user.id == current_user.id and is_disabled:
        raise HTTPException(409, "You cannot disable your own account")
    _preserve_enabled_administrator(
        user, enabled_ids, role=user.role, is_disabled=is_disabled, db=db
    )
    try:
        _apply_account_status(user, is_disabled, db)
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise HTTPException(
            503, "Account status could not be saved. Please retry."
        ) from None
    db.refresh(user)
    return user


def delete_user(user_id: int, db: Session, current_user: User) -> None:
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, current_user)
    if current_user.id == user_id:
        raise HTTPException(
            status_code=403, detail="You cannot delete your own account"
        )
    if not policy.is_admin(current_user):
        raise HTTPException(status_code=403, detail="Only admins can delete users")
    enabled_ids = _lock_enabled_administrators(db, current_user)
    user = db.get(User, user_id, with_for_update=True, populate_existing=True)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )
    _preserve_enabled_administrator(
        user, enabled_ids, role=user.role, is_disabled=True, db=db
    )
    db.delete(user)
    commit_deletion(
        db, "User owns domains, glossaries or other assets and cannot be deleted"
    )


def save_start_page(user: User, domain_id: int | None, db: Session) -> User:
    # Validate the chosen domain against the signed-in user's exact responsibilities.
    if domain_id is not None and not any(
        assignment.domain_id == domain_id for assignment in user.domain_responsibilities
    ):
        raise HTTPException(422, "Choose a Data Domain assigned to you.")
    user.start_domain_id = domain_id
    db.commit()
    db.refresh(user)
    return user
