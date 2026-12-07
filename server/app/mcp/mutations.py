"""Recover caller-owned Use Case creation without persisting tool content."""

import hashlib
import json
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.authorization.principal import AgentPrincipal, Principal
from app.external_agents.model import ExternalAgent
from app.mcp.mutation_model import UseCaseCreationRequest
from app.use_cases import service
from app.use_cases.model import UseCase
from app.use_cases.schemas import UseCaseWrite
from app.users.model import User


def create_use_case(
    data: UseCaseWrite, db: Session, actor: Principal, request_id: UUID
) -> UseCase:
    # Lock the stable caller, as Issue creation does, so concurrent retries share one current database view.
    agent = isinstance(actor, AgentPrincipal)
    identity = actor.agent_id if agent else actor.id
    model = ExternalAgent if agent else User
    caller = db.scalar(
        select(model)
        .where(model.id == identity)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if caller is None or (isinstance(caller, User) and caller.is_disabled):
        raise HTTPException(403, "Caller is unavailable")
    if isinstance(caller, ExternalAgent) and (
        not caller.enabled
        or not isinstance(actor, AgentPrincipal)
        or caller.domain_id != actor.domain_id
        or caller.domain_role != actor.domain_role
        or "use_case_create" not in caller.permissions
    ):
        raise HTTPException(403, "Caller authority changed")
    service.authorize_use_case_creation(data, db, actor)
    kind = "agent" if agent else "user"
    request_hash = hashlib.sha256(str(request_id).encode()).hexdigest()
    payload_hash = hashlib.sha256(
        json.dumps(
            data.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()
    previous = db.scalar(
        select(UseCaseCreationRequest)
        .where(
            UseCaseCreationRequest.caller_kind == kind,
            UseCaseCreationRequest.caller_id == identity,
            UseCaseCreationRequest.request_hash == request_hash,
        )
        .with_for_update()
    )
    if previous is not None:
        # A consumed key is never recycled, even when its original resource has subsequently been removed.
        if previous.payload_hash != payload_hash:
            raise HTTPException(
                409, "Creation request ID was already used with different input"
            )
        # Authentication may have opened an older repeatable-read snapshot; recover through a current read.
        saved = db.scalar(
            select(UseCase)
            .where(UseCase.id == previous.use_case_id)
            .with_for_update(of=UseCase)
            .execution_options(populate_existing=True)
        )
        if saved is None:
            raise HTTPException(404, "Use case not found")
        service.require_use_case_editor(actor, saved.domain_id, db)
        # Recovery is a successful mutation invocation too; its receipt needs no separate logging checkout.
        db.commit()
        return saved
    # Retry evidence, normal Change audit records and the MCP receipt all commit with the new Use Case.
    saved = service.create_use_case(data, db, actor, commit=False)
    db.flush()
    db.add(
        UseCaseCreationRequest(
            caller_kind=kind,
            caller_id=identity,
            request_hash=request_hash,
            payload_hash=payload_hash,
            use_case_id=saved.id,
        )
    )
    return service.commit_use_case(saved, db)
