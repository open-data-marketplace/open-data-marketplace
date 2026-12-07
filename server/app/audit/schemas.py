"""Read-only administrator contracts for retained change history."""

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.audit.vocabulary import (
    LEGACY_AUDIT_SCHEMA_VERSION,
    AuditEventCategory,
    AuditOperation,
    AuditOutcome,
    AuditSource,
    AuditSubjectType,
)

__all__ = ["AuditActorKind", "AuditLogEntry", "AuditLogPage", "AuditOperation"]

AuditActorKind = Literal[
    "user", "agent", "application", "assistant", "system", "anonymous"
]


class AuditLogEntry(BaseModel):
    # Identity labels come from current profiles; retained IDs still identify deleted actors.
    id: int
    timestamp: datetime
    actor_kind: AuditActorKind
    user_id: int | None
    username: str | None
    email: str | None
    agent_id: int | None
    agent_name: str | None
    application_id: int | None = None
    application_name: str | None = None
    operation: AuditOperation
    object_type: str
    object_id: str
    description: str
    # Structured fields are absent on legacy receipts; they are never invented for them.
    event_id: str | None = None
    schema_version: int = LEGACY_AUDIT_SCHEMA_VERSION
    event_category: AuditEventCategory | None = None
    subject_type: AuditSubjectType | None = None
    subject_id: str | None = None
    changes: dict[str, object] | None = None
    event_metadata: dict[str, object] | None = None
    actor_id: str | None = None
    on_behalf_of_user_id: int | None = None
    credential_id: str | None = None
    request_id: str | None = None
    correlation_id: str | None = None
    transaction_id: str | None = None
    operation_id: str | None = None
    sequence_no: int | None = None
    source: AuditSource | None = None
    outcome: AuditOutcome | None = None
    data_domain_id: int | None = None
    application_domain_id: int | None = None

    @field_validator("schema_version", mode="before")
    @classmethod
    def legacy_schema_version(cls, value: int | None) -> int:
        # Receipts written before versioning used the original unstructured contract.
        return LEGACY_AUDIT_SCHEMA_VERSION if value is None else value

    @field_validator("timestamp")
    @classmethod
    def timestamp_in_utc(cls, value: datetime) -> datetime:
        # MySQL stores audit instants in UTC without a timezone; browsers need an explicit offset.
        return (
            value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        )


class AuditLogPage(BaseModel):
    # The filtered total drives paging without downloading the full retained history.
    items: list[AuditLogEntry]
    total: int = Field(ge=0)
    offset: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
