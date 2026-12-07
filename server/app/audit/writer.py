"""Central audit writer: one validated event becomes one authoritative record.

The writer joins the caller's open database transaction. It never commits, never
opens its own session and never hides a failure, so a business change and its audit
record succeed or fail together. The owning service remains responsible for commit.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import event, select
from sqlalchemy.orm import Session, SessionTransaction

from app.audit.changes import (
    MAX_CHANGES_BYTES,
    MAX_METADATA_BYTES,
    AuditPayloadError,
    bounded_json,
    build_changes,
)
from app.audit.context import (
    AuditContext,
    clear_audited_writes,
    current_audit_context,
    mark_audited_write,
)
from app.audit.events import AuditEvent
from app.audit.metrics import record_metric
from app.audit.model import AuditRecord, AuditRecordSubject
from app.audit.request_scope import current_scope
from app.audit.vocabulary import CURRENT_AUDIT_SCHEMA_VERSION
from app.authorization.principal import (
    AgentPrincipal,
    ApplicationPrincipal,
    PublicationPrincipal,
)

_TRANSACTION_KEY = "audit_transaction_id"
_SEQUENCE_KEY = "audit_sequences"


class AuditWriteError(RuntimeError):
    """The audit record could not be stored; the business transaction was rolled back."""


@dataclass(frozen=True)
class PersistedAuditEvent:
    """Identifiers of a stored event, for callers that return an audit reference."""

    id: int
    event_id: str
    transaction_id: str
    sequence_no: int


def actor_columns(actor: PublicationPrincipal) -> dict[str, object]:
    """Translate the authenticated principal into the retained actor attribution."""
    if isinstance(actor, ApplicationPrincipal):
        return {
            "actor_kind": "application",
            "user_id": None,
            "agent_id": None,
            "application_id": actor.application_id,
        }
    if isinstance(actor, AgentPrincipal):
        return {
            "actor_kind": "agent",
            "user_id": None,
            "agent_id": actor.agent_id,
            "application_id": None,
        }
    return {
        "actor_kind": "user",
        "user_id": actor.id,
        "agent_id": None,
        "application_id": None,
    }


def context_columns(context: AuditContext) -> dict[str, object]:
    """Translate the trusted context into the retained actor attribution."""
    return {
        "actor_kind": context.actor_kind,
        # An unverified caller has no actor ID; none is invented for them.
        "actor_id": None if context.actor_kind == "anonymous" else context.actor_id,
        "user_id": context.user_id,
        "agent_id": context.agent_id,
        "application_id": context.application_id,
    }


def resolve_context(
    db: Session, actor: PublicationPrincipal | AuditContext | None
) -> AuditContext:
    """Return the verified attribution for an event, refusing to guess one."""
    if isinstance(actor, AuditContext):
        return actor
    if actor is not None:
        return AuditContext.for_principal(actor)
    context = current_audit_context(db)
    if context is None:
        raise AuditWriteError("An audit event requires a trusted audit context")
    return context


def current_transaction_id(db: Session) -> str:
    """Return the identifier shared by every event of the open database transaction."""
    transaction_id = db.info.get(_TRANSACTION_KEY)
    if transaction_id is None:
        transaction_id = str(uuid4())
        db.info[_TRANSACTION_KEY] = transaction_id
    return transaction_id


def next_sequence_no(db: Session, transaction_id: str) -> int:
    """Number events within their transaction so their order can be replayed."""
    sequences: dict[str, int] = db.info.setdefault(_SEQUENCE_KEY, {})
    sequences[transaction_id] = sequences.get(transaction_id, 0) + 1
    return sequences[transaction_id]


@event.listens_for(Session, "after_transaction_end")
def reset_transaction_grouping(db: Session, transaction: SessionTransaction) -> None:
    # Savepoints belong to the outer business transaction; only its end closes the group.
    if transaction.parent is None:
        db.info.pop(_TRANSACTION_KEY, None)
        db.info.pop(_SEQUENCE_KEY, None)
        clear_audited_writes(db)


def _scope_request_id() -> str | None:
    scope = current_scope()
    return scope.request_id if scope else None


def _context_metadata(
    context: AuditContext, metadata: dict[str, object] | None
) -> dict[str, object] | None:
    # Authorization scope and assistant origin explain how the actor was allowed to act.
    extra: dict[str, object] = {}
    if context.scopes:
        extra["scopes"] = list(context.scopes)
    if context.references:
        extra["references"] = dict(context.references)
    if not extra:
        return metadata
    return {**(metadata or {}), "actor_context": extra}


def build_record(
    db: Session, audit_event: AuditEvent, context: AuditContext
) -> tuple[dict[str, object], AuditEvent]:
    """Validate and serialize one event; nothing is written, so failures are clean."""
    try:
        changes = (
            build_changes(audit_event.change_model or "", audit_event.field_changes)
            if audit_event.field_changes
            else None
        )
        changes = bounded_json(changes, MAX_CHANGES_BYTES, "changes")
        metadata = bounded_json(
            _context_metadata(context, audit_event.metadata),
            MAX_METADATA_BYTES,
            "metadata",
        )
    except AuditPayloadError:
        raise
    except Exception as error:
        # Only the failure class is counted; the payload itself is never logged.
        record_metric("serialization_failures", reason=type(error).__name__)
        raise
    if context.actor_kind == "anonymous" and audit_event.category != "security":
        raise AuditWriteError("An unauthenticated caller cannot own a business event")
    primary = audit_event.primary_or_none
    timestamp = datetime.now(UTC).replace(tzinfo=None)
    transaction_id = audit_event.transaction_id or current_transaction_id(db)
    record: dict[str, object] = {
        "timestamp": timestamp,
        **context_columns(context),
        "operation": audit_event.operation,
        "object_type": audit_event.object_type
        or (primary.type if primary else "security"),
        "object_id": audit_event.object_id or (primary.id if primary else "none"),
        "description": audit_event.description,
        "event_id": str(uuid4()),
        "schema_version": CURRENT_AUDIT_SCHEMA_VERSION,
        "event_category": audit_event.category,
        "on_behalf_of_user_id": audit_event.on_behalf_of_user_id
        or context.on_behalf_of_user_id,
        "credential_id": audit_event.credential_id or context.credential_id,
        "subject_type": primary.type if primary else None,
        "subject_id": primary.id if primary else None,
        "changes": changes,
        "event_metadata": metadata,
        "request_id": audit_event.request_id
        or context.request_id
        or _scope_request_id(),
        "correlation_id": audit_event.correlation_id or context.correlation_id,
        "transaction_id": transaction_id,
        "operation_id": audit_event.operation_id or context.operation_id,
        "sequence_no": next_sequence_no(db, transaction_id),
        "source": audit_event.source or context.source,
        "outcome": audit_event.outcome,
        "data_domain_id": audit_event.data_domain_id,
        "application_domain_id": audit_event.application_domain_id,
        "created_at": timestamp,
        "updated_at": timestamp,
    }
    return record, audit_event


_LOOKUP_CHUNK = 500


def prepare_events(
    db: Session, events: Sequence[tuple[AuditEvent, AuditContext]]
) -> list[tuple[dict[str, object], AuditEvent]]:
    """Validate and serialize every event before any of them is written."""
    return [build_record(db, audit_event, context) for audit_event, context in events]


def insert_prepared(
    db: Session, built: Sequence[tuple[dict[str, object], AuditEvent]]
) -> list[PersistedAuditEvent]:
    """Insert prepared events and their subject links on the caller's transaction.

    Records are inserted in one batch and subject links in a second, so large imports
    do not pay one round trip per row. Failures propagate; the caller unwinds.
    """
    if not built:
        return []
    records = [record for record, _ in built]
    # Core inserts bypass ORM flush hooks, so auditing never audits itself.
    connection = db.connection()
    connection.execute(AuditRecord.__table__.insert(), records)
    ids: dict[str, int] = {}
    event_ids = [str(record["event_id"]) for record in records]
    for start in range(0, len(event_ids), _LOOKUP_CHUNK):
        chunk = event_ids[start : start + _LOOKUP_CHUNK]
        for row_id, event_id in connection.execute(
            select(AuditRecord.id, AuditRecord.event_id).where(
                AuditRecord.event_id.in_(chunk)
            )
        ):
            if event_id is not None:
                ids[event_id] = row_id
    links = []
    persisted = []
    for record, audit_event in built:
        record_id = ids.get(str(record["event_id"]))
        if record_id is None:
            raise AuditWriteError("The audit record identifier was not returned")
        persisted.append(
            PersistedAuditEvent(
                record_id,
                str(record["event_id"]),
                str(record["transaction_id"]),
                int(str(record["sequence_no"])),
            )
        )
        links.extend(
            {
                "audit_record_id": record_id,
                "subject_type": subject.type,
                "subject_id": subject.id,
                "relationship": subject.relationship,
                "created_at": record["created_at"],
                "updated_at": record["updated_at"],
            }
            for subject in audit_event.subjects
        )
    if links:
        connection.execute(AuditRecordSubject.__table__.insert(), links)
    mark_audited_write(db)
    record_metric("events_written", len(persisted))
    return persisted


def write_audit_event(
    db: Session,
    audit_event: AuditEvent,
    *,
    actor: PublicationPrincipal | AuditContext | None = None,
) -> PersistedAuditEvent:
    """Validate, serialize and insert one event with its subject associations."""
    context = resolve_context(db, actor)
    # Everything that can be rejected is checked before the first write, so a bad
    # payload never leaves a partial or misleading success record behind.
    prepared = prepare_events(db, [(audit_event, context)])
    try:
        return insert_prepared(db, prepared)[0]
    except Exception as error:
        # A caller that swallowed this error must not still commit the business change.
        db.rollback()
        record_metric("writer_failures", reason=type(error).__name__)
        raise AuditWriteError("The audit record could not be stored") from None
