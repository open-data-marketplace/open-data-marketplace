from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    Cookie,
    Depends,
    HTTPException,
    Query,
    Response,
    status,
)

from app.application_domains.responsibility import TechnicalResponsibilityRole
from app.authorization.policy import is_admin
from app.core.config import session_cookie_secure
from app.core.dependencies import (
    SESSION_COOKIE,
    CurrentUser,
    DatabaseSession,
    OptionalUser,
    get_current_user,
)
from app.core.security import (
    SESSION_MAX_AGE_SECONDS,
    create_session_token,
)
from app.users import service
from app.users.model import User
from app.users.oidc_settings import auth_settings
from app.users.roles import PlatformRole
from app.users.schemas import (
    AuthenticatedUser,
    DBModel,
    LoginRequest,
    ManagedUserPage,
    RegisterRequest,
    StartPagePreference,
    UserDetailResponse,
    UserIdentity,
    UserOwnedEntityCollection,
    UserOwnedEntityPage,
    UserOwnerOptionsPage,
    UserResponse,
    UserStatusUpdate,
    UserUpdate,
)

router = APIRouter()


def require_local_auth() -> None:
    # Enterprise-only deployments cannot bypass SSO through registration or passwords.
    if auth_settings().auth_mode == "oidc":
        raise HTTPException(403, "Local authentication is disabled")


def set_session_cookie(response: Response, user: User) -> None:
    # Issue cookies only for the saved session generation of this account.
    response.set_cookie(
        SESSION_COOKIE,
        create_session_token(user.id, session_version=user.session_version),
        max_age=SESSION_MAX_AGE_SECONDS,
        httponly=True,
        samesite="lax",
        secure=session_cookie_secure(),
    )
    response.headers["Cache-Control"] = "no-store"


@router.post(
    "/auth/register",
    response_model=AuthenticatedUser,
    status_code=status.HTTP_201_CREATED,
)
def register(data: RegisterRequest, response: Response, db: DatabaseSession) -> User:
    require_local_auth()
    user = service.register(data, db)
    set_session_cookie(response, user)
    return user


@router.post("/auth/login", response_model=AuthenticatedUser)
def login(data: LoginRequest, response: Response, db: DatabaseSession) -> User:
    require_local_auth()
    user = service.login(data, db)
    set_session_cookie(response, user)
    return user


@router.get("/auth/me", response_model=AuthenticatedUser)
def read_current_user(
    user: Annotated[User, Depends(get_current_user)], response: Response
) -> User:
    # Session-backed profile data must stay out of shared caches.
    response.headers["Cache-Control"] = "no-store"
    return user


@router.get("/auth/session", response_model=AuthenticatedUser | None)
def read_optional_session(user: OptionalUser, response: Response) -> User | None:
    # Public startup restores one session without turning an absent cookie into a failed request.
    response.headers["Cache-Control"] = "no-store"
    return user


@router.put("/auth/preferences/start-page", response_model=AuthenticatedUser)
def save_start_page(
    data: StartPagePreference, user: CurrentUser, db: DatabaseSession
) -> User:
    return service.save_start_page(user, data.start_domain_id, db)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    db: DatabaseSession,
    session_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> Response:
    # Revoke copied cookies before telling the browser that sign-out succeeded.
    service.revoke_sessions(session_token, db)
    response = Response(
        status_code=status.HTTP_204_NO_CONTENT, headers={"Cache-Control": "no-store"}
    )
    response.delete_cookie(
        SESSION_COOKIE, httponly=True, samesite="lax", secure=session_cookie_secure()
    )
    return response


@router.post(
    "/users",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    responses={409: {"description": "Username is already taken"}},
)
def create_user(
    user_data: DBModel, db: DatabaseSession, current_user: CurrentUser
) -> User:
    return service.create_user(user_data, db, current_user)


@router.get("/users", response_model=list[UserIdentity])
def list_users(
    db: DatabaseSession,
    current_user: CurrentUser,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> list[UserIdentity]:
    # Bound legacy callers while administrators use the paginated directory contract.
    return service.list_users(db, offset=offset, limit=limit)


@router.get("/users/identities", response_model=list[UserIdentity])
def get_user_identities(
    db: DatabaseSession,
    current_user: CurrentUser,
    ids: Annotated[list[int], Query(min_length=1, max_length=100)],
) -> list[UserIdentity]:
    # Look up only identities referenced by the current screen, including retained disabled owners.
    return service.get_user_identities(db, ids)


@router.get("/users/search", response_model=UserOwnerOptionsPage)
def search_user_owner_options(
    db: DatabaseSession,
    current_user: CurrentUser,
    search: Annotated[str, Query(max_length=255)] = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    active: bool = True,
) -> UserOwnerOptionsPage:
    # Shared selectors offer eligible owners without exposing a disabled-account search.
    if not active and not is_admin(current_user):
        raise HTTPException(403, "Disabled-account search requires an administrator")
    return service.search_user_owner_options(
        db, search=search, limit=limit, active=active
    )


@router.get("/admin/users", response_model=ManagedUserPage)
def list_managed_users(
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    search: Annotated[str, Query(max_length=255)] = "",
    role: PlatformRole | None = None,
    domain_id: Annotated[int | None, Query(gt=0)] = None,
    technical_role: TechnicalResponsibilityRole | None = None,
    account_status: Literal["active", "disabled"] | None = None,
) -> ManagedUserPage:
    # Bound each directory request while keeping search and counts independent of the current page.
    return service.list_managed_users(
        db,
        current_user,
        offset=offset,
        limit=limit,
        search=search,
        role=role,
        domain_id=domain_id,
        technical_role=technical_role,
        account_status=account_status,
    )


@router.get(
    "/users/{user_id}",
    response_model=UserDetailResponse,
    responses={404: {"description": "User not found"}},
)
def get_user(
    user_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    preview_limit: Annotated[
        int,
        Query(
            ge=1,
            le=20,
            description="Maximum items per owned-entity preview; totals remain complete.",
        ),
    ] = 5,
) -> UserDetailResponse:
    """Every signed-in reader can inspect a profile and ownership; account administration remains separate."""
    return service.read_user_details(user_id, db, current_user, preview_limit)


@router.get(
    "/users/{user_id}/owned-entities",
    response_model=UserOwnedEntityPage,
    responses={404: {"description": "User not found"}},
)
def get_user_owned_entities(
    user_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    collection: UserOwnedEntityCollection,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> UserOwnedEntityPage:
    """Show signed-in users a page of the requested user's owned entities."""
    return service.read_user_owned_entities(
        user_id, db, current_user, collection=collection, offset=offset, limit=limit
    )


@router.put("/users/{user_id}", response_model=UserResponse)
def update_user(
    user_id: int,
    user_data: UserUpdate,
    response: Response,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> User:
    # Keep the password-changing browser signed in while revoking its old cookies.
    user = service.update_user(user_id, user_data, db, current_user)
    if user_data.password is not None and current_user.id == user.id:
        set_session_cookie(response, user)
    return user


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(
    user_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> Response:
    service.delete_user(user_id, db, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch("/users/{user_id}/status", response_model=UserResponse)
def set_account_status(
    user_id: int,
    data: UserStatusUpdate,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> User:
    # A dedicated action lets administrators choose suspension instead of deletion.
    return service.set_account_status(user_id, data.is_disabled, db, current_user)
