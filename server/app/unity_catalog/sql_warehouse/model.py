"""Atomic phase receipts, incremental coverage and minimized provider audit observations."""

from datetime import datetime

from pydantic import JsonValue
from sqlalchemy import DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base
from app.core.database.types import JSON, String


class SqlExtractionPhase(Base):
    # A completed phase is replay-safe when a worker restarts after losing a commit acknowledgement.
    __tablename__ = "unity_sql_extraction_phase"
    run_id: Mapped[int] = mapped_column(
        ForeignKey("source_system_sync_run.id", ondelete="CASCADE"), primary_key=True
    )
    phase: Mapped[str] = mapped_column(String(64, collation="C"), primary_key=True)
    scope_key: Mapped[str] = mapped_column(String(64, collation="C"))
    outcome: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON)
    window_start: Mapped[datetime | None] = mapped_column(DateTime)
    window_end: Mapped[datetime | None] = mapped_column(DateTime)


class SqlExtractionCheckpoint(Base):
    # Scope-qualified checkpoints cannot allow a narrow scan to skip broader historical evidence.
    __tablename__ = "unity_sql_extraction_checkpoint"
    source_system_id: Mapped[int] = mapped_column(
        ForeignKey("source_system.id", ondelete="CASCADE"), primary_key=True
    )
    scope_key: Mapped[str] = mapped_column(String(64, collation="C"), primary_key=True)
    phase: Mapped[str] = mapped_column(String(64, collation="C"), primary_key=True)
    completed_through: Mapped[datetime] = mapped_column(DateTime)


class DatabricksAuditEvent(Base):
    # Provider audit is separate from Marketplace's own immutable audit trail; raw request/response bodies are not retained.
    __tablename__ = "unity_databricks_audit_event"
    source_system_id: Mapped[int] = mapped_column(
        ForeignKey("source_system.id", ondelete="CASCADE"), primary_key=True
    )
    fingerprint: Mapped[str] = mapped_column(
        String(64, collation="C"), primary_key=True
    )
    event_time: Mapped[datetime] = mapped_column(DateTime, index=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("source_system_sync_run.id", ondelete="RESTRICT")
    )
    context: Mapped[dict[str, JsonValue]] = mapped_column(JSON)
