"""Audit identities survive deletion of the actor and the affected object."""

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    Computed,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.audit.vocabulary import (
    AUDIT_EVENT_CATEGORIES,
    AUDIT_OUTCOMES,
    AUDIT_SOURCES,
    AUDIT_SUBJECT_RELATIONSHIPS,
    AUDIT_SUBJECT_TYPES,
)
from app.core.database.base import PRECISE_DATETIME, Base
from app.core.database.types import JSON, String, Text


def _in_list(column: str, values: tuple[str, ...]) -> str:
    # Controlled vocabularies are also enforced by MySQL, not only by the writer.
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


class AuditRecord(Base):
    """The authoritative, append-only event. Legacy receipts keep new columns NULL."""

    # Deliberately omit foreign keys: deleting an account must not erase its attribution.
    __tablename__ = "audit_record"
    __table_args__ = (
        Index("ix_audit_record_timestamp", "timestamp"),
        Index("ix_audit_record_user_id", "user_id"),
        Index("ix_audit_record_object", "object_type", "object_id"),
        UniqueConstraint("event_id", name="uq_audit_record_event_id"),
        # Primary-subject history in time order without joining the association table.
        Index(
            "ix_audit_record_subject",
            "subject_type",
            "subject_id",
            "timestamp",
        ),
        Index("ix_audit_record_agent_id", "agent_id"),
        Index("ix_audit_record_data_domain", "data_domain_id", "timestamp"),
        Index(
            "ix_audit_record_application_domain",
            "application_domain_id",
            "timestamp",
        ),
        Index("ix_audit_record_correlation_id", "correlation_id"),
        Index("ix_audit_record_operation_id", "operation_id"),
        Index("ix_audit_record_transaction", "transaction_id", "sequence_no"),
        # Version 2 receipts must be complete; legacy receipts leave these unset.
        CheckConstraint(
            "schema_version IS NULL OR schema_version < 2 OR ("
            "event_id IS NOT NULL AND event_category IS NOT NULL "
            "AND outcome IS NOT NULL AND (event_category = 'security' OR "
            "(subject_type IS NOT NULL AND subject_id IS NOT NULL)))",
            name="ck_audit_record_v2_complete",
        ),
        CheckConstraint(
            "subject_type IS NULL OR " + _in_list("subject_type", AUDIT_SUBJECT_TYPES),
            name="ck_audit_record_subject_type",
        ),
        CheckConstraint(
            "event_category IS NULL OR "
            + _in_list("event_category", AUDIT_EVENT_CATEGORIES),
            name="ck_audit_record_event_category",
        ),
        CheckConstraint(
            "outcome IS NULL OR " + _in_list("outcome", AUDIT_OUTCOMES),
            name="ck_audit_record_outcome",
        ),
        CheckConstraint(
            "source IS NULL OR " + _in_list("source", AUDIT_SOURCES),
            name="ck_audit_record_source",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    timestamp: Mapped[datetime] = mapped_column(PRECISE_DATETIME, nullable=False)
    actor_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    user_id: Mapped[int | None] = mapped_column(nullable=True)
    agent_id: Mapped[int | None] = mapped_column(nullable=True)
    application_id: Mapped[int | None] = mapped_column(nullable=True, index=True)
    operation: Mapped[str] = mapped_column(String(16), nullable=False)
    object_type: Mapped[str] = mapped_column(String(100), nullable=False)
    object_id: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    # Versioned, structured event contract. NULL means the legacy receipt never captured it.
    event_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    schema_version: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    event_category: Mapped[str | None] = mapped_column(String(16), nullable=True)
    on_behalf_of_user_id: Mapped[int | None] = mapped_column(nullable=True)
    # Identifies the credential record only; token material is never stored.
    credential_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    subject_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    subject_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    changes: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    event_metadata: Mapped[dict[str, object] | None] = mapped_column(
        JSON, nullable=True
    )
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    transaction_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    operation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    sequence_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # Historical attribution snapshots without foreign keys, like the actor references.
    data_domain_id: Mapped[int | None] = mapped_column(nullable=True)
    application_domain_id: Mapped[int | None] = mapped_column(nullable=True)
    # Stable actor label; the only identifier for system and assistant actors.
    actor_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class AuditRecordSubject(Base):
    """Retrieval index linking one audit event to each logical subject it concerns.

    The event itself stays in audit_record; this table never stores event content.
    The subject identifier is a plain string with no foreign key, so history remains
    readable after the subject is deleted.
    """

    __tablename__ = "audit_record_subject"
    __table_args__ = (
        # One event may not mention the same subject twice, even with another role.
        UniqueConstraint(
            "audit_record_id",
            "subject_type",
            "subject_id",
            name="uq_audit_record_subject_member",
        ),
        # At most one primary subject per event; MySQL has no partial unique index.
        UniqueConstraint(
            "primary_audit_record_id", name="uq_audit_record_subject_primary"
        ),
        # Subject history (primary, related and affected) in one index range scan.
        Index(
            "ix_audit_record_subject_lookup",
            "subject_type",
            "subject_id",
            "audit_record_id",
        ),
        CheckConstraint(
            _in_list("subject_type", AUDIT_SUBJECT_TYPES),
            name="ck_audit_record_subject_link_type",
        ),
        CheckConstraint(
            _in_list("relationship", AUDIT_SUBJECT_RELATIONSHIPS),
            name="ck_audit_record_subject_link_relationship",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    # Cascade exists only for separately authorized retention jobs; application guards
    # reject deleting audit records and associations.
    audit_record_id: Mapped[int] = mapped_column(
        ForeignKey(
            "audit_record.id",
            name="fk_audit_record_subject_audit_record",
            ondelete="CASCADE",
        ),
        nullable=False,
    )
    subject_type: Mapped[str] = mapped_column(String(32), nullable=False)
    subject_id: Mapped[str] = mapped_column(String(255), nullable=False)
    relationship: Mapped[str] = mapped_column(String(16), nullable=False)
    primary_audit_record_id: Mapped[int | None] = mapped_column(
        Integer,
        Computed(
            "IF(relationship = 'primary', audit_record_id, NULL)", persisted=False
        ),
        nullable=True,
    )
