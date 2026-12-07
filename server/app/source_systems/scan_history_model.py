"""Durable operational context and grouped diagnostics, without object-level errors."""

from datetime import datetime
from typing import Literal

from pydantic import JsonValue
from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import PRECISE_DATETIME, Base
from app.core.database.types import JSON, String
from app.source_systems.model import SourceSystemSyncStatus
from app.source_systems.scan_diagnostics import Severity, Stage


class ScanOperation(Base):
    # Scan outcomes stay in the existing run; standalone catalog requests own their outcome here.
    __tablename__ = "source_scan_operation"
    __table_args__ = (
        UniqueConstraint("run_id", name="uq_scan_operation_run"),
        ForeignKeyConstraint(
            ["run_id", "source_system_id"],
            ["source_system_sync_run.id", "source_system_sync_run.source_system_id"],
            name="fk_scan_operation_run_source",
            ondelete="CASCADE",
        ),
        Index("ix_scan_operation_source_time", "source_system_id", "created_at", "id"),
        CheckConstraint(
            "operation IN ('metadata_scan', 'catalog_listing', 'quality_scan', 'lineage_extraction')",
            name="ck_scan_operation_kind",
        ),
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'partially_succeeded', 'failed', 'cancelled')",
            name="ck_scan_operation_status",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    source_system_id: Mapped[int] = mapped_column(
        ForeignKey("source_system.id", ondelete="CASCADE")
    )
    run_id: Mapped[int | None] = mapped_column(Integer)
    operation: Mapped[
        Literal[
            "metadata_scan", "catalog_listing", "quality_scan", "lineage_extraction"
        ]
    ] = mapped_column(String(30, collation="C"))
    origin: Mapped[str] = mapped_column(String(30, collation="C"))
    requested_by_id: Mapped[int | None] = mapped_column(Integer)
    correlation_id: Mapped[str | None] = mapped_column(String(32, collation="C"))
    connector_type: Mapped[str] = mapped_column(String(100, collation="C"))
    configuration_revision: Mapped[str | None] = mapped_column(
        String(64, collation="C")
    )
    application_revision: Mapped[str | None] = mapped_column(String(40, collation="C"))
    context: Mapped[dict[str, JsonValue]] = mapped_column(JSON)
    # Only standalone listings use these fields; joined runs remain the authority for scans.
    status: Mapped[SourceSystemSyncStatus] = mapped_column(String(30, collation="C"))
    started_at: Mapped[datetime | None] = mapped_column(PRECISE_DATETIME)
    completed_at: Mapped[datetime | None] = mapped_column(PRECISE_DATETIME)
    inventory_complete: Mapped[bool | None]
    catalogs_discovered: Mapped[int | None] = mapped_column(Integer)
    error_code: Mapped[str | None] = mapped_column(String(100, collation="C"))


class ScanDiagnostic(Base):
    # One aggregate per category replaces potentially millions of individual object failures.
    __tablename__ = "source_scan_diagnostic"
    __table_args__ = (
        UniqueConstraint(
            "operation_id", "stage", "severity", "code", name="uq_scan_diagnostic_group"
        ),
        CheckConstraint("occurrences > 0", name="ck_scan_diagnostic_count"),
        CheckConstraint(
            "severity IN ('warning', 'error')", name="ck_scan_diagnostic_severity"
        ),
        CheckConstraint(
            "stage IN ('connection', 'list_catalogs', 'read_metadata', 'finalization', 'execution')",
            name="ck_scan_diagnostic_stage",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    operation_id: Mapped[int] = mapped_column(
        ForeignKey("source_scan_operation.id", ondelete="CASCADE")
    )
    stage: Mapped[Stage] = mapped_column(String(30, collation="C"))
    severity: Mapped[Severity] = mapped_column(String(10, collation="C"))
    code: Mapped[str] = mapped_column(String(100, collation="C"))
    occurrences: Mapped[int] = mapped_column(Integer)


class ScanScopeHistory(Base):
    """Retained namespace outcomes, independent of disposable discovery epochs."""

    __tablename__ = "source_scan_scope_history"
    __table_args__ = (
        UniqueConstraint("run_id", "scope_id", name="uq_scan_scope_history"),
        Index("ix_scan_scope_history_order", "run_id", "started_at", "id"),
        CheckConstraint(
            "kind IN ('catalog', 'database', 'schema')",
            name="ck_scan_scope_history_kind",
        ),
        CheckConstraint(
            "status IN ('processing', 'completed', 'warning', 'failed', 'cancelled', 'skipped')",
            name="ck_scan_scope_history_status",
        ),
        CheckConstraint(
            "missing_detection IN ('not_assessed', 'performed', 'partial', 'withheld', 'not_requested')",
            name="ck_scan_scope_history_missing",
        ),
        CheckConstraint(
            "observed >= 0 AND created >= 0 AND updated >= 0 AND unchanged >= 0 AND excluded >= 0 AND (marked_missing IS NULL OR marked_missing >= 0)",
            name="ck_scan_scope_history_counts",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("source_system_sync_run.id", ondelete="CASCADE")
    )
    scope_id: Mapped[str] = mapped_column(String(700, collation="C"))
    parent_scope_id: Mapped[str | None] = mapped_column(String(700, collation="C"))
    kind: Mapped[str] = mapped_column(String(10, collation="C"))
    name: Mapped[str] = mapped_column(String(255, collation="C"))
    status: Mapped[str] = mapped_column(
        String(12, collation="C"), default="processing", server_default="processing"
    )
    # These are evidence/application times, not an invented remote-discovery stopwatch.
    started_at: Mapped[datetime] = mapped_column(PRECISE_DATETIME)
    completed_at: Mapped[datetime | None] = mapped_column(PRECISE_DATETIME)
    finished_at: Mapped[datetime | None] = mapped_column(PRECISE_DATETIME)
    observed: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    updated: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    unchanged: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    excluded: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    marked_missing: Mapped[int | None] = mapped_column(Integer)
    missing_detection: Mapped[str] = mapped_column(
        String(20, collation="C"),
        default="not_assessed",
        server_default="not_assessed",
    )
    missing_reason: Mapped[str | None] = mapped_column(String(100, collation="C"))
    # Maps are bounded by connector object kinds, controlled causes and fixed milestone names.
    listed_by_type: Mapped[dict[str, int]] = mapped_column(
        JSON, default=dict, server_default=text("'{}'::jsonb")
    )
    enumeration_counts: Mapped[dict[str, int]] = mapped_column(
        JSON, default=dict, server_default=text("'{}'::jsonb")
    )
    diagnostics: Mapped[dict[str, int]] = mapped_column(
        JSON, default=dict, server_default=text("'{}'::jsonb")
    )
    milestones: Mapped[dict[str, str]] = mapped_column(
        JSON, default=dict, server_default=text("'{}'::jsonb")
    )
    discovery: Mapped[dict[str, JsonValue]] = mapped_column(
        JSON, default=dict, server_default=text("'{}'::jsonb")
    )
