"""Human-administrator application registration and credential lifecycle."""

from fastapi import APIRouter, Response

from app.core.dependencies import CurrentUser, DatabaseSession
from app.external_agents import service as credentials
from app.external_applications import service
from app.external_applications.permission_catalogue import (
    PERMISSION_GROUPS,
    ApplicationApiPermissionGroup,
)
from app.external_applications.schemas import (
    ExternalApplicationConfiguration,
    ExternalApplicationRead,
    ExternalApplicationTokenCreate,
    ExternalApplicationTokenCreated,
    ExternalApplicationTokenRead,
)

router = APIRouter(prefix="/admin/external-applications", tags=["Server settings"])


def no_store(response: Response) -> None:
    # Registry and one-time credentials must never be cached by intermediaries.
    response.headers["Cache-Control"] = "no-store"


@router.get("", response_model=list[ExternalApplicationRead])
def list_applications(db: DatabaseSession, actor: CurrentUser, response: Response):
    # Keep application registrations isolated from the existing agent inventory.
    no_store(response)
    return service.list_applications(db, actor)


@router.post("", response_model=ExternalApplicationRead, status_code=201)
def create_application(
    data: ExternalApplicationConfiguration,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
):
    # Registration does not create a token implicitly.
    no_store(response)
    return service.create_application(db, actor, data)


@router.get("/permissions", response_model=list[ApplicationApiPermissionGroup])
def permission_catalogue(actor: CurrentUser, response: Response):
    # Administrators configure only the reviewed capabilities shown in the shared catalogue.
    credentials.require_admin(actor)
    no_store(response)
    return PERMISSION_GROUPS


@router.get("/{application_id}", response_model=ExternalApplicationRead)
def read_application(
    application_id: int, db: DatabaseSession, actor: CurrentUser, response: Response
):
    # An agent ID is never an application detail.
    no_store(response)
    return service.get_application(db, actor, application_id)


@router.put("/{application_id}", response_model=ExternalApplicationRead)
def update_application(
    application_id: int,
    data: ExternalApplicationConfiguration,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
):
    # Current authority changes only after administrator validation.
    no_store(response)
    return service.update_application(db, actor, application_id, data)


@router.delete("/{application_id}", status_code=204)
def delete_application(application_id: int, db: DatabaseSession, actor: CurrentUser):
    # Deletion revokes every credential while retaining immutable publication identities.
    service.delete_application(db, actor, application_id)


@router.post(
    "/{application_id}/tokens",
    response_model=ExternalApplicationTokenCreated,
    status_code=201,
)
def generate_token(
    application_id: int,
    data: ExternalApplicationTokenCreate,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
):
    # This response is the sole disclosure of the newly generated bearer secret.
    no_store(response)
    record, secret = service.issue_token(db, actor, application_id, data)
    return ExternalApplicationTokenCreated(
        **ExternalApplicationTokenRead.model_validate(record).model_dump(), token=secret
    )


@router.patch(
    "/{application_id}/tokens/{token_id}", response_model=ExternalApplicationTokenRead
)
def change_expiry(
    application_id: int,
    token_id: int,
    data: ExternalApplicationTokenCreate,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
):
    # Reuse active-token expiry policy after checking registration and credential ownership.
    no_store(response)
    service.owned_token(db, actor, application_id, token_id)
    return credentials.change_expiry(
        db, actor, token_id, data, kind="external_application"
    )


@router.post(
    "/{application_id}/tokens/{token_id}/rotate",
    response_model=ExternalApplicationTokenCreated,
    status_code=201,
)
def rotate_token(
    application_id: int,
    token_id: int,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
):
    # Rotation atomically revokes the old secret and preserves identity and expiry.
    no_store(response)
    service.owned_token(db, actor, application_id, token_id)
    record, secret = credentials.rotate_token(
        db, actor, token_id, kind="external_application"
    )
    return ExternalApplicationTokenCreated(
        **ExternalApplicationTokenRead.model_validate(record).model_dump(), token=secret
    )


@router.post(
    "/{application_id}/tokens/{token_id}/expire",
    response_model=ExternalApplicationTokenRead,
)
def expire_token(
    application_id: int,
    token_id: int,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
):
    # Immediate expiry retains the inventory receipt, matching agent token behavior.
    no_store(response)
    service.owned_token(db, actor, application_id, token_id)
    return credentials.expire_token(db, actor, token_id, kind="external_application")


@router.delete("/{application_id}/tokens/{token_id}", status_code=204)
def revoke_token(
    application_id: int, token_id: int, db: DatabaseSession, actor: CurrentUser
):
    # Revocation is permanent; an expired or revoked token cannot be resurrected.
    service.owned_token(db, actor, application_id, token_id)
    credentials.revoke_token(db, actor, token_id, kind="external_application")


@router.delete("/{application_id}/tokens/{token_id}/entry", status_code=204)
def delete_token(
    application_id: int, token_id: int, db: DatabaseSession, actor: CurrentUser
):
    # Remove credential material without removing the application's publication attribution.
    service.owned_token(db, actor, application_id, token_id)
    credentials.delete_token(db, actor, token_id, kind="external_application")
