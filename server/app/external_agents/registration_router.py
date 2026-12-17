"""Stable agent registration and generated MCP documentation beside compatible token APIs."""

import asyncio
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.audit.service import set_audit_actor
from app.core.dependencies import CurrentUser, DatabaseSession
from app.external_agents import service
from app.external_agents.catalogue import reference
from app.external_agents.model import ExternalAgent
from app.external_agents.schemas import (
    AgentConfiguration,
    ExternalAgentCredentialCreate,
    ExternalAgentRead,
    ExternalAgentTokenCreated,
    ExternalAgentTokenRead,
    McpReference,
)
from app.users.model import User

router = APIRouter(prefix="/admin/external-agents", tags=["Server settings"])
reference_router = APIRouter(tags=["Developer reference"])


def registered_agent(db: Session, actor: User, agent_id: int) -> ExternalAgent:
    # An application ID or archived registration must never select an agent's authority.
    service.require_admin(actor)
    agent = db.get(
        ExternalAgent, agent_id, with_for_update=True, populate_existing=True
    )
    if agent is None or agent.deleted_at is not None:
        raise HTTPException(404, "External agent not found")
    return agent


@router.get("", response_model=list[ExternalAgentRead])
def list_registrations(db: DatabaseSession, actor: CurrentUser, response: Response):
    # Include registrations with no credentials, and retain inactive token prefixes for review.
    service.require_admin(actor)
    response.headers["Cache-Control"] = "no-store"
    return list(
        db.scalars(
            select(ExternalAgent)
            .where(ExternalAgent.deleted_at.is_(None))
            .options(selectinload(ExternalAgent.tokens))
            .order_by(ExternalAgent.id.desc())
        )
    )


@router.post("", response_model=ExternalAgentRead, status_code=201)
def create_registration(
    data: AgentConfiguration,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
):
    # Registration creates identity only; an empty permission selection stays empty for every role.
    service.require_admin(actor)
    service.validate_configuration(db, data)
    set_audit_actor(db, actor)
    agent = ExternalAgent(**data.model_dump(), created_by_id=actor.id)
    db.add(agent)
    db.commit()
    db.refresh(agent)
    response.headers["Cache-Control"] = "no-store"
    return agent


@router.put("/{agent_id}", response_model=ExternalAgentRead)
def update_registration(
    agent_id: int,
    data: AgentConfiguration,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
):
    # Credentials all resolve the same current authority; saving never fills in prerequisite grants.
    agent = registered_agent(db, actor, agent_id)
    service.validate_configuration(db, data)
    set_audit_actor(db, actor)
    for field, value in data.model_dump().items():
        setattr(agent, field, value)
    # Compatible token inventories must show the identity's current name and purpose as well.
    for token in agent.tokens:
        token.name, token.description = data.name, data.description
    db.commit()
    db.refresh(agent)
    response.headers["Cache-Control"] = "no-store"
    return agent


@router.post(
    "/{agent_id}/tokens", response_model=ExternalAgentTokenCreated, status_code=201
)
def issue_registered_credential(
    agent_id: int,
    data: ExternalAgentCredentialCreate,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
):
    # A new credential inherits no issuer rights and does not change the registration's grants.
    agent = registered_agent(db, actor, agent_id)
    set_audit_actor(db, actor)
    record, secret = service.issue_credential(db, actor, agent, data.expires_at)
    db.commit()
    db.refresh(record)
    response.headers["Cache-Control"] = "no-store"
    return ExternalAgentTokenCreated.model_validate(
        {**ExternalAgentTokenRead.model_validate(record).model_dump(), "token": secret}
    )


@router.delete("/{agent_id}", status_code=204)
def archive_registration(agent_id: int, db: DatabaseSession, actor: CurrentUser):
    # Archive identity without erasing audit attribution or reusing the agent's stable identifier.
    agent = registered_agent(db, actor, agent_id)
    set_audit_actor(db, actor)
    agent.enabled = False
    agent.deleted_at = datetime.now(UTC).replace(tzinfo=None)
    db.commit()


@reference_router.get("/developer/mcp-reference", response_model=McpReference)
def mcp_developer_reference(response: Response) -> McpReference:
    # Like OpenAPI, registry schemas are public descriptions; no tool is executed by this endpoint.
    from app.mcp.tools import mcp

    response.headers["Cache-Control"] = "no-store"
    return reference(asyncio.run(mcp.get_tools()))
