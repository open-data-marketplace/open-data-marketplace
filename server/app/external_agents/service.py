"""Issue, revoke and authenticate external agent credentials."""

import hashlib
import secrets
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.audit.security import record_security_event
from app.audit.service import set_audit_actor
from app.authorization import policy
from app.authorization.principal import AgentPrincipal, Principal
from app.domains.model import Domain
from app.external_agents.model import ExternalAgent, ExternalAgentToken, ExternalClient
from app.external_agents.schemas import (
    AgentConfiguration,
    ExternalAgentTokenCreate,
    ExternalAgentTokenExpiryUpdate,
)
from app.users.model import User


def current_agent(
    db: Session, actor: AgentPrincipal, permissions: set[str], *, lock: bool = False
) -> AgentPrincipal:
    # Fence integration writes against concurrent grant, domain, enabled-state and credential changes.
    if not isinstance(actor, AgentPrincipal):
        raise HTTPException(403, "An independent External agent is required")
    agent = db.get(
        ExternalAgent,
        actor.agent_id,
        populate_existing=True,
        with_for_update={"key_share": True} if lock else False,
    )
    # Revocation and expiry apply to the presented credential independently of the agent's registration.
    token = db.get(
        ExternalAgentToken,
        actor.credential_id,
        populate_existing=True,
        with_for_update={"of": ExternalAgentToken} if lock else False,
    )
    now = datetime.now(UTC).replace(tzinfo=None)
    if (
        agent is None
        or agent.deleted_at is not None
        or not agent.enabled
        or agent.domain_id != actor.domain_id
        or token is None
        or token.agent_id != agent.id
        or token.revoked_at is not None
        or token.expires_at is not None
        and token.expires_at <= now
        or db.get(Domain, actor.domain_id) is None
    ):
        raise HTTPException(401, "Invalid or inactive agent credential")
    # A previously authenticated principal cannot retain grants removed from the stored allow-list.
    if not permissions.issubset(agent.permissions):
        raise HTTPException(403, "Required agent permission is missing")
    return AgentPrincipal(
        agent.id,
        token.id,
        agent.name,
        actor.domain_id,
        agent.domain_role,
        frozenset(agent.permissions),
    )


def require_admin(actor: Principal) -> None:
    # Server configuration belongs exclusively to platform administrators.
    if not policy.is_admin(actor):
        raise HTTPException(status_code=403, detail="Administrator access required")


def list_tokens(
    db: Session, actor: User, *, kind: str = "external_agent"
) -> list[ExternalAgentToken]:
    # Include inactive credentials so administrators can review their agent inventory.
    require_admin(actor)
    return list(
        db.scalars(
            select(ExternalAgentToken)
            .where(credential_scope(kind))
            .order_by(ExternalAgentToken.id.desc())
        )
    )


def create_token(
    db: Session, actor: User, data: ExternalAgentTokenCreate
) -> tuple[ExternalAgentToken, str]:
    # A high-entropy credential supports lookup by digest without storing the bearer secret.
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    require_admin(actor)
    validate_configuration(db, data)
    agent = ExternalAgent(
        **data.model_dump(exclude={"expires_at"}), created_by_id=actor.id
    )
    db.add(agent)
    db.flush()
    record, token = issue_credential(db, actor, agent, data.expires_at)
    db.commit()
    db.refresh(record)
    return record, token


def revoke_token(
    db: Session, actor: User, token_id: int, *, kind: str = "external_agent"
) -> None:
    # Revocation is idempotent and takes effect on the next MCP tool invocation.
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    require_admin(actor)
    record = db.get(ExternalAgentToken, token_id)
    record = require_credential_kind(record, kind)
    if record.revoked_at is None:
        record.revoked_at = datetime.now(UTC).replace(tzinfo=None)
        db.commit()


def authenticate_token(db: Session, authorization: str) -> AgentPrincipal:
    # Agent-only authentication never resolves an ApplicationPrincipal, including MCP discovery.
    record = authenticate_credential(db, authorization)
    if record.application is not None:
        raise HTTPException(
            401,
            "Application credentials are limited to explicitly supported application APIs",
        )
    agent = record.agent
    if (
        agent is None
        or not agent.enabled
        or agent.domain_id is None
        or agent.domain_role not in {"reader", "steward", "lead_data_steward"}
    ):
        raise HTTPException(401, "Agent is disabled or requires configuration")
    principal = AgentPrincipal(
        agent.id,
        record.id,
        agent.name,
        agent.domain_id,
        agent.domain_role,
        frozenset(agent.permissions),
    )
    set_audit_actor(db, principal)
    return principal


def issue_credential(
    db: Session, actor: User, client: ExternalClient, expires_at: datetime | None
) -> tuple[ExternalAgentToken, str]:
    # Only a digest and identifying prefix persist; the caller receives this secret exactly once.
    secret = "mkt_" + secrets.token_urlsafe(32)
    record = ExternalAgentToken(
        agent_id=client.id,
        name=client.name,
        description=client.description,
        token_hash=hashlib.sha256(secret.encode()).hexdigest(),
        token_prefix=secret[:12],
        created_by_id=actor.id,
        expires_at=expires_at.astimezone(UTC).replace(tzinfo=None)
        if expires_at
        else None,
    )
    db.add(record)
    db.flush()
    return record, secret


def authenticate_credential(db: Session, authorization: str) -> ExternalAgentToken:
    # Both external identity types use the same digest, expiry and revocation checks.
    scheme, _, token = authorization.partition(" ")
    record = None
    if scheme.lower() == "bearer" and token.startswith("mkt_") and len(token) == 47:
        record = db.scalar(
            select(ExternalAgentToken).where(
                ExternalAgentToken.token_hash
                == hashlib.sha256(token.encode()).hexdigest()
            )
        )
    now = datetime.now(UTC).replace(tzinfo=None)
    if (
        record is None
        or record.revoked_at is not None
        or (record.expires_at is not None and record.expires_at <= now)
    ):
        if record is None:
            reason = "credential_invalid"
        elif record.revoked_at is not None:
            reason = "credential_revoked"
        else:
            reason = "credential_expired"
        # Only the credential record ID is kept; the presented token is never stored.
        record_security_event(
            "authenticate",
            reason,
            outcome="failure",
            source="mcp",
            credential_id=str(record.id) if record is not None else None,
        )
        raise HTTPException(
            status_code=401, detail="Invalid or inactive external credential"
        )
    return record


def require_credential_kind(
    record: ExternalAgentToken | None, kind: str = "external_agent"
) -> ExternalAgentToken:
    # A numeric credential ID cannot cross the agent/application management boundary.
    if record is None:
        raise HTTPException(404, "External credential not found")
    client = record.client or record.agent
    if (client is not None and client.client_type != kind) or (
        client is None and (record.agent_id is not None or kind != "external_agent")
    ):
        raise HTTPException(404, "External credential not found")
    return record


def credential_scope(kind: str = "external_agent"):
    # Legacy unconfigured credentials stay in the agent inventory, never the application registry.
    selected = ExternalAgentToken.agent_id.in_(
        select(ExternalClient.id).where(ExternalClient.client_type == kind)
    )
    return (
        or_(selected, ExternalAgentToken.agent_id.is_(None))
        if kind == "external_agent"
        else selected
    )


def change_expiry(
    db: Session,
    actor: User,
    token_id: int,
    data: ExternalAgentTokenExpiryUpdate,
    *,
    kind: str = "external_agent",
) -> ExternalAgentToken:
    # Serialize lifecycle changes so cleanup cannot race an extension of the same token.
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    require_admin(actor)
    record = db.scalar(
        select(ExternalAgentToken)
        .where(ExternalAgentToken.id == token_id)
        .with_for_update(of=ExternalAgentToken)
    )
    record = require_credential_kind(record, kind)
    now = datetime.now(UTC).replace(tzinfo=None)
    if record.revoked_at is not None or (
        record.expires_at is not None and record.expires_at <= now
    ):
        raise HTTPException(
            status_code=409,
            detail="Inactive tokens cannot be reactivated. Generate a new token.",
        )
    record.expires_at = (
        data.expires_at.astimezone(UTC).replace(tzinfo=None)
        if data.expires_at
        else None
    )
    db.commit()
    db.refresh(record)
    return record


def expire_token(
    db: Session, actor: User, token_id: int, *, kind: str = "external_agent"
) -> ExternalAgentToken:
    # Immediate expiry uses the server clock and never postpones an existing expiry.
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    require_admin(actor)
    record = db.scalar(
        select(ExternalAgentToken)
        .where(ExternalAgentToken.id == token_id)
        .with_for_update(of=ExternalAgentToken)
    )
    record = require_credential_kind(record, kind)
    # The existing MySQL column stores seconds; truncate to avoid rounding expiry into the future.
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    if record.expires_at is None or record.expires_at > now:
        record.expires_at = now
        db.commit()
    db.refresh(record)
    return record


def delete_token(
    db: Session, actor: User, token_id: int, *, kind: str = "external_agent"
) -> None:
    # Deleting an inventory entry also permanently removes its bearer credential.
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    require_admin(actor)
    record = db.get(ExternalAgentToken, token_id)
    record = require_credential_kind(record, kind)
    db.delete(record)
    db.commit()


def cleanup_tokens(
    db: Session, actor: User, *, kind: str = "external_agent"
) -> list[ExternalAgentToken]:
    # Bulk cleanup removes only entries already revoked or expired at execution time.
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    require_admin(actor)
    now = datetime.now(UTC).replace(tzinfo=None)
    db.execute(
        delete(ExternalAgentToken).where(
            credential_scope(kind),
            or_(
                ExternalAgentToken.revoked_at.is_not(None),
                ExternalAgentToken.expires_at <= now,
            ),
        )
    )
    db.commit()
    return list_tokens(db, actor, kind=kind)


def validate_configuration(db: Session, data: AgentConfiguration) -> None:
    # Exact domain assignment must refer to a current domain; hierarchy never broadens authority.
    if db.get(Domain, data.domain_id) is None:
        raise HTTPException(422, "Select an existing domain")


def configure_agent(
    db: Session, actor: User, token_id: int, data: AgentConfiguration
) -> ExternalAgentToken:
    # Every credential of an agent observes the same current authority immediately after save.
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    require_admin(actor)
    validate_configuration(db, data)
    credential = db.get(ExternalAgentToken, token_id)
    credential = require_credential_kind(credential)
    agent = credential.agent
    if agent is None:
        agent = ExternalAgent(created_by_id=actor.id)
        db.add(agent)
        credential.agent = agent
    for key, value in data.model_dump().items():
        setattr(agent, key, value)
    for token in (
        db.scalars(
            select(ExternalAgentToken).where(ExternalAgentToken.agent_id == agent.id)
        )
        if agent.id
        else [credential]
    ):
        token.name, token.description = data.name, data.description
    db.commit()
    db.refresh(credential)
    return credential


def rotate_token(
    db: Session, actor: User, token_id: int, *, kind: str = "external_agent"
) -> tuple[ExternalAgentToken, str]:
    # Rotate the secret atomically while retaining the same identity, domain and tool permissions.
    # Attribute this change before any helper writes or commits.
    set_audit_actor(db, actor)
    require_admin(actor)
    old = db.scalar(
        select(ExternalAgentToken)
        .where(ExternalAgentToken.id == token_id)
        .with_for_update(of=ExternalAgentToken)
    )
    old = require_credential_kind(old, kind)
    client = old.client or old.agent
    if client is None:
        raise HTTPException(404, "Configured external credential not found")
    if (
        not old.enabled
        or old.revoked_at is not None
        or (
            old.expires_at is not None
            and old.expires_at <= datetime.now(UTC).replace(tzinfo=None)
        )
    ):
        raise HTTPException(409, "Only active configured credentials can be rotated")
    token, secret = issue_credential(
        db,
        actor,
        client,
        old.expires_at.replace(tzinfo=UTC) if old.expires_at else None,
    )
    old.revoked_at = datetime.now(UTC).replace(tzinfo=None)
    db.commit()
    db.refresh(token)
    return token, secret
