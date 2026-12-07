"""Admin-only service health, statistics and explicit startup commands."""

from typing import Annotated, cast

from fastapi import APIRouter, Cookie, Depends, Request, Response

from app.authorization.policy import require_admin
from app.core.database.session import SessionLocal
from app.core.dependencies import SESSION_COOKIE, get_current_user
from app.users.model import User

from .runtime import SemanticServiceController
from .schemas import SemanticPrepareRequest, SemanticServicesStatus, SemanticSetupStatus
from .setup import SemanticSetupService

router = APIRouter(prefix="/admin/semantic-services", tags=["Server settings"])


def admin_actor(
    session_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> User:
    # Release authentication's database connection before provider probes or subprocess startup.
    with SessionLocal() as db:
        actor = get_current_user(db, session_token)
        require_admin(actor)
        return actor


AdminActor = Annotated[User, Depends(admin_actor)]


def get_controller(request: Request, actor: AdminActor) -> SemanticServiceController:
    # Reuse the lifecycle-owned controller and its existing embedding/vector resources.
    return cast(
        SemanticServiceController, request.app.state.semantic_service_controller
    )


Controller = Annotated[SemanticServiceController, Depends(get_controller)]


@router.get("", response_model=SemanticServicesStatus)
async def status(
    actor: AdminActor, controller: Controller, response: Response
) -> SemanticServicesStatus:
    # Operational information must remain fresh and private to the administrator.
    response.headers["Cache-Control"] = "no-store"
    return await controller.status(actor)


@router.post("/embedding/start", response_model=SemanticServicesStatus, status_code=202)
async def start_embedding(
    actor: AdminActor, controller: Controller, response: Response
) -> SemanticServicesStatus:
    # Acknowledgement is distinct from readiness; polling reports actual completed startup.
    response.headers["Cache-Control"] = "no-store"
    await controller.start_embedding(actor)
    return await controller.status(actor)


@router.post("/indexing/start", response_model=SemanticServicesStatus, status_code=202)
async def start_indexing(
    actor: AdminActor, controller: Controller, response: Response
) -> SemanticServicesStatus:
    # The database reservation makes repeated start requests safe across API processes.
    response.headers["Cache-Control"] = "no-store"
    await controller.start_indexing(actor)
    return await controller.status(actor)


@router.get("/setup", response_model=SemanticSetupStatus)
async def setup(
    actor: AdminActor, controller: Controller, response: Response
) -> SemanticSetupStatus:
    """Expose approved deployment metadata without credentials or infrastructure URLs."""
    response.headers["Cache-Control"] = "no-store"
    return await SemanticSetupService(controller).status(actor)


@router.post("/prepare", response_model=SemanticSetupStatus)
async def prepare(
    body: SemanticPrepareRequest,
    actor: AdminActor,
    controller: Controller,
    response: Response,
) -> SemanticSetupStatus:
    """Preparation never queues a full catalogue rebuild."""
    response.headers["Cache-Control"] = "no-store"
    return await SemanticSetupService(controller).prepare(actor, body)


@router.post("/start", response_model=SemanticSetupStatus)
async def start_ready(
    actor: AdminActor, controller: Controller, response: Response
) -> SemanticSetupStatus:
    """Return readiness only after the existing worker publishes a healthy heartbeat."""
    response.headers["Cache-Control"] = "no-store"
    return await SemanticSetupService(controller).start(actor)
