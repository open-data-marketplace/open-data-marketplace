"""Bounded, administrator-only browsing without changing append-only receipts."""

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.audit.model import AuditRecord
from app.audit.schemas import (
    AuditActorKind,
    AuditLogEntry,
    AuditLogPage,
    AuditOperation,
)
from app.authorization.policy import require_admin
from app.external_agents.model import ExternalAgent, ExternalApplication
from app.users.model import User


def list_audit_records(
    db: Session,
    actor: User,
    *,
    offset: int = 0,
    limit: int = 100,
    operation: AuditOperation | None = None,
    actor_kind: AuditActorKind | None = None,
    actor_search: str = "",
) -> AuditLogPage:
    # Audit history includes private governance changes and therefore requires a human administrator.
    require_admin(actor)
    query = audit_projection()
    # Filter before counting and paging; escape SQL wildcards so searches are literal text.
    if operation:
        query = query.where(AuditRecord.operation == operation)
    if actor_kind:
        query = query.where(AuditRecord.actor_kind == actor_kind)
    search = actor_search.strip()
    if search:
        matches = [
            User.username.icontains(search, autoescape=True),
            User.email.icontains(search, autoescape=True),
            ExternalAgent.name.icontains(search, autoescape=True),
            query.selected_columns.application_name.icontains(search, autoescape=True),
        ]
        if search.isascii() and search.isdecimal() and len(search) <= 10:
            # Exact stable-ID matching remains available after an actor's profile is deleted.
            identifier = int(search)
            if identifier <= 2_147_483_647:
                matches.extend(
                    [
                        AuditRecord.agent_id == identifier,
                        AuditRecord.application_id == identifier,
                        AuditRecord.user_id == identifier,
                    ]
                )
        query = query.where(or_(*matches))
    total = (
        db.scalar(query.with_only_columns(func.count(), maintain_column_froms=True))
        or 0
    )
    # Timestamp ties use the receipt ID, keeping page boundaries deterministic.
    records = db.execute(
        query.order_by(AuditRecord.timestamp.desc(), AuditRecord.id.desc())
        .offset(offset)
        .limit(limit)
    ).mappings()
    entries = []
    for row in records:
        entry = AuditLogEntry.model_validate(row)
        if entry.object_type == "asset":
            from app.audit.explorer import safe_changes

            # Apply today's definition-retention policy to older receipts without altering immutable history.
            entry = entry.model_copy(update={"changes": safe_changes(entry)})
        entries.append(entry)
    return AuditLogPage(
        items=entries,
        total=total,
        offset=offset,
        limit=limit,
    )


def audit_projection():
    # Both administrator views use the same retained event and typed actor labels.
    application_identity = aliased(ExternalApplication)
    query = (
        select(
            AuditRecord.id,
            AuditRecord.timestamp,
            AuditRecord.actor_kind,
            AuditRecord.user_id,
            User.username,
            User.email,
            # Current profile names label human actors; no historical name is invented.
            func.coalesce(
                func.nullif(func.trim(User.display_name), ""),
                func.nullif(
                    func.trim(func.concat_ws(" ", User.firstname, User.lastname)), ""
                ),
                User.username,
            ).label("user_display_name"),
            AuditRecord.agent_id,
            ExternalAgent.name.label("agent_name"),
            AuditRecord.application_id,
            application_identity.name.label("application_name"),
            AuditRecord.operation,
            AuditRecord.object_type,
            AuditRecord.object_id,
            AuditRecord.description,
            AuditRecord.event_id,
            AuditRecord.schema_version,
            AuditRecord.event_category,
            AuditRecord.subject_type,
            AuditRecord.subject_id,
            AuditRecord.changes,
            AuditRecord.event_metadata,
            AuditRecord.actor_id,
            AuditRecord.on_behalf_of_user_id,
            AuditRecord.credential_id,
            AuditRecord.request_id,
            AuditRecord.correlation_id,
            AuditRecord.transaction_id,
            AuditRecord.operation_id,
            AuditRecord.sequence_no,
            AuditRecord.source,
            AuditRecord.outcome,
            AuditRecord.data_domain_id,
            AuditRecord.application_domain_id,
        )
        .select_from(AuditRecord)
        .outerjoin(
            User, and_(AuditRecord.actor_kind == "user", User.id == AuditRecord.user_id)
        )
        .outerjoin(
            ExternalAgent,
            and_(
                AuditRecord.actor_kind == "agent",
                ExternalAgent.id == AuditRecord.agent_id,
            ),
        )
    )
    # Application names join their own typed identity, never the External Agent relationship.
    query = query.outerjoin(
        application_identity,
        and_(
            AuditRecord.actor_kind == "application",
            application_identity.id == AuditRecord.application_id,
        ),
    )
    return query
