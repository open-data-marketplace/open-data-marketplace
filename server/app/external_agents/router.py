"""Session-authenticated server settings for external agents."""

from fastapi import APIRouter, Response
from sqlalchemy import select

from app.core.dependencies import CurrentUser, DatabaseSession
from app.external_agents import service
from app.external_agents.model import AgentInvocation
from app.external_agents.schemas import (
    AgentConfiguration,
    AgentInvocationRead,
    AgentToolOption,
    ExternalAgentTokenCreate,
    ExternalAgentTokenCreated,
    ExternalAgentTokenExpiryUpdate,
    ExternalAgentTokenRead,
)

router = APIRouter(prefix="/admin/external-agent-tokens", tags=["Server settings"])


@router.get("/tools", response_model=list[AgentToolOption])
def list_tools(actor: CurrentUser) -> list[AgentToolOption]:
    # Administrators configure grants using a server-owned catalogue, never caller-supplied tool names.
    service.require_admin(actor)
    import asyncio

    from app.external_agents.catalogue import permission_options
    from app.mcp.tools import mcp

    return permission_options(asyncio.run(mcp.get_tools()))


@router.get("/audit", response_model=list[AgentInvocationRead])
def read_audit(
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
    agent_id: int | None = None,
):
    # A bounded audit feed makes tool decisions attributable without exposing metadata contents.
    service.require_admin(actor)
    response.headers["Cache-Control"] = "no-store"
    query = (
        select(AgentInvocation)
        .where(AgentInvocation.caller_kind == "agent")
        .order_by(AgentInvocation.id.desc())
        .limit(100)
    )
    if agent_id is not None:
        query = query.where(AgentInvocation.agent_id == agent_id)
    return list(db.scalars(query))


@router.put("/{token_id}/configuration", response_model=ExternalAgentTokenRead)
def configure_agent(
    token_id: int,
    data: AgentConfiguration,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
):
    # Saving configuration never changes or reveals a credential secret.
    response.headers["Cache-Control"] = "no-store"
    return service.configure_agent(db, actor, token_id, data)


@router.post("/{token_id}/rotate", response_model=ExternalAgentTokenCreated)
def rotate_token(
    token_id: int, db: DatabaseSession, actor: CurrentUser, response: Response
):
    # Administrators receive a replacement secret once; the previous credential stops immediately.
    response.headers["Cache-Control"] = "no-store"
    record, token = service.rotate_token(db, actor, token_id)
    return ExternalAgentTokenCreated(
        **ExternalAgentTokenRead.model_validate(record).model_dump(), token=token
    )


@router.get("", response_model=list[ExternalAgentTokenRead])
def list_tokens(db: DatabaseSession, actor: CurrentUser, response: Response):
    # Credential metadata should not be cached by shared intermediaries.
    response.headers["Cache-Control"] = "no-store"
    return service.list_tokens(db, actor)


@router.post("", response_model=ExternalAgentTokenCreated, status_code=201)
def create_token(
    data: ExternalAgentTokenCreate,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
):
    # Deliver the new secret only to the administrator who created it.
    response.headers["Cache-Control"] = "no-store"
    record, token = service.create_token(db, actor, data)
    return ExternalAgentTokenCreated(
        **ExternalAgentTokenRead.model_validate(record).model_dump(), token=token
    )


@router.delete("/inactive", response_model=list[ExternalAgentTokenRead])
def cleanup_tokens(db: DatabaseSession, actor: CurrentUser, response: Response):
    # Return the remaining inventory so the browser reflects the server's cleanup result.
    response.headers["Cache-Control"] = "no-store"
    return service.cleanup_tokens(db, actor)


@router.patch("/{token_id}", response_model=ExternalAgentTokenRead)
def change_expiry(
    token_id: int,
    data: ExternalAgentTokenExpiryUpdate,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
):
    # Extend or shorten an active token's lifetime without revealing its secret again.
    response.headers["Cache-Control"] = "no-store"
    return service.change_expiry(db, actor, token_id, data)


@router.post("/{token_id}/expire", response_model=ExternalAgentTokenRead)
def expire_token(
    token_id: int, db: DatabaseSession, actor: CurrentUser, response: Response
):
    # Let administrators stop a token immediately while retaining its inventory entry.
    response.headers["Cache-Control"] = "no-store"
    return service.expire_token(db, actor, token_id)


@router.delete("/{token_id}/entry", status_code=204)
def delete_token(token_id: int, db: DatabaseSession, actor: CurrentUser):
    # Permanent removal requires its own explicit browser confirmation.
    service.delete_token(db, actor, token_id)


@router.delete("/{token_id}", status_code=204)
def revoke_token(token_id: int, db: DatabaseSession, actor: CurrentUser):
    # Keep the inventory record while permanently disabling its credential.
    service.revoke_token(db, actor, token_id)
