from datetime import datetime
from typing import Literal, TypedDict

from pydantic import JsonValue
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    UniqueConstraint,
    false,
    text,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.application_domains.model import ApplicationDomain
from app.core.database.base import PRECISE_DATETIME, Base
from app.core.database.types import JSON, SensitiveString, String, Text
from app.domains.model import Domain

MANUAL_SOURCE_TYPE = "manual"

SourceSystemSyncTriggerType = Literal["manual", "scheduled", "api"]
SourceSystemSyncStatus = Literal[
    "queued", "running", "succeeded", "partially_succeeded", "failed", "cancelled"
]


class SourceQualityMetrics(TypedDict, total=False):
    """Optional whole counters distinguish unmeasured work from a measured zero."""

    checks_seen: int
    checks_created: int
    checks_updated: int
    results_received: int
    results_created: int
    results_duplicate: int
    results_skipped: int
    mapping_failures: int


# Keep shared-run quality counters typed and reject malformed direct database writes.
QUALITY_METRICS_CONSTRAINT = (
    "quality_metrics_json IS NULL OR (jsonb_typeof(quality_metrics_json) = 'object' "
    "AND quality_metrics_json - ARRAY["
    + ", ".join(f"'{key}'" for key in SourceQualityMetrics.__annotations__)
    + "]::text[] = '{}'::jsonb AND "
    + " AND ".join(
        f"(quality_metrics_json -> '{key}' IS NULL OR "
        f"(jsonb_typeof(quality_metrics_json -> '{key}') = 'number' AND "
        f"(quality_metrics_json ->> '{key}') ~ '^[0-9]+$'))"
        for key in SourceQualityMetrics.__annotations__
    )
    + ")"
)


class SourceSystem(Base):
    # Only the Administrator's atomic deletion workflow may release protected source dependencies.
    is_deleting: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # Each worker claim advances the source fence; a previous owner can never regain mutation authority.
    execution_generation: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default="0"
    )
    # Source administrators own this optional setting; group publication never changes it.
    import_lineage: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    lineage_configuration: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON)
    """A platform instance that technical Assets originate from.

    `source_type` is a free-form machine-readable code so new platforms need no
    schema or client change. No connection settings or credentials live here.
    """

    __tablename__ = "source_system"
    __table_args__ = (
        ForeignKeyConstraint(
            ["active_scan_policy_id", "id"],
            ["source_scan_policy.id", "source_scan_policy.source_system_id"],
            name="fk_source_active_scan_policy",
            use_alter=True,
            ondelete="RESTRICT",
        ),
        UniqueConstraint("code", name="uq_source_system_code"),
        UniqueConstraint("name", name="uq_source_system_name"),
        Index("ix_source_system_source_type", "source_type"),
        Index("ix_source_system_environment", "environment"),
        Index("ix_source_system_is_active", "is_active"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    active_scan_policy_id: Mapped[int | None] = mapped_column(Integer)
    code: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_type: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    environment: Mapped[str | None] = mapped_column(String(100), nullable=True)
    external_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    application_owner_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "users.id", name="fk_source_system_application_owner", ondelete="SET NULL"
        ),
        nullable=True,
        index=True,
    )
    # Null explicitly identifies an Enterprise Shared Capability; domain deletion must not broaden scope.
    data_domain_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "domain.id", name="fk_source_system_data_domain", ondelete="RESTRICT"
        ),
        nullable=True,
        index=True,
    )
    data_domain: Mapped[Domain | None] = relationship(lazy="joined")
    # Application context is optional and independent of Data Domain and lineage permissions.
    application_domain_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "application_domain.id",
            name="fk_source_system_application_domain",
            ondelete="RESTRICT",
        ),
        nullable=True,
        index=True,
    )
    application_domain: Mapped[ApplicationDomain | None] = relationship(lazy="joined")
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )

    connection: Mapped["SourceSystemConnection | None"] = relationship(
        back_populates="source_system", passive_deletes="all"
    )
    sync_schedule: Mapped["SourceSystemSyncSchedule | None"] = relationship(
        back_populates="source_system", passive_deletes="all"
    )


class SourceSystemConnection(Base):
    __tablename__ = "source_system_connection"
    __table_args__ = (
        UniqueConstraint(
            "source_system_id", name="uq_source_system_connection_source_system"
        ),
        Index("ix_source_system_connection_connector_type", "connector_type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source_system_id: Mapped[int] = mapped_column(
        ForeignKey(
            "source_system.id",
            name="fk_source_system_connection_source_system",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    connector_type: Mapped[str] = mapped_column(String(100), nullable=False)
    host: Mapped[str] = mapped_column(String(255), nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False)
    database_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    username: Mapped[str] = mapped_column(String(255), nullable=False)
    encrypted_password: Mapped[str | None] = mapped_column(Text, nullable=True)
    connection_options_json: Mapped[dict[str, JsonValue] | None] = mapped_column(
        JSON, nullable=True
    )
    ssl_mode: Mapped[str | None] = mapped_column(String(100), nullable=True)
    is_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    credential_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    last_connection_test_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True
    )
    last_connection_test_status: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )
    last_connection_test_message: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )

    source_system: Mapped[SourceSystem] = relationship(back_populates="connection")

    @property
    def credentials_configured(self) -> bool:
        return bool(self.encrypted_password)


class SourceSystemSyncSchedule(Base):
    __tablename__ = "source_system_sync_schedule"
    __table_args__ = (
        UniqueConstraint(
            "source_system_id", name="uq_source_system_sync_schedule_source_system"
        ),
        Index(
            "ix_source_system_sync_schedule_enabled_next_run",
            "is_enabled",
            "next_run_at",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source_system_id: Mapped[int] = mapped_column(
        ForeignKey(
            "source_system.id",
            name="fk_source_system_sync_schedule_source_system",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    is_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    interval_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cron_expression: Mapped[str | None] = mapped_column(String(255), nullable=True)
    timezone: Mapped[str] = mapped_column(
        String(100), nullable=False, default="UTC", server_default="UTC"
    )
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_enqueued_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    source_system: Mapped[SourceSystem] = relationship(back_populates="sync_schedule")


class SourceSystemSyncRun(Base):
    # Submission feedback belongs to this response only, never to execution history.
    __allow_unmapped__ = True
    submission_message: str | None = None
    submission_id: int | None = None
    submission_outcome: str | None = None
    coalescing_digest: Mapped[str | None] = mapped_column(String(64, collation="C"))

    # Private request-to-worker identity lives alongside the run, outside public snapshots.
    log_correlation_id: Mapped[str | None] = mapped_column(String(32))
    # Bounded activity is committed with each safe unit, independently of browser connections.
    progress_json: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON)
    # All connectors share operational receipts; quality executions remain separate evidence.
    external_batch_id: Mapped[str | None] = mapped_column(SensitiveString(255))
    quality_metrics_json: Mapped[SourceQualityMetrics | None] = mapped_column(JSON)
    diagnostics_json: Mapped[list[dict[str, JsonValue]] | None] = mapped_column(JSON)
    inventory_complete: Mapped[bool | None] = mapped_column(Boolean)
    # Effective execution limits are pinned once; telemetry delivery cannot change them.
    performance_settings: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON)
    # Tokens are private worker ownership, independent from immutable policy/provider input snapshots.
    execution_generation: Mapped[int | None] = mapped_column(BigInteger)
    lease_token: Mapped[str | None] = mapped_column(String(36))
    lease_expires_at: Mapped[datetime | None] = mapped_column(PRECISE_DATETIME)
    # The validated upload and opt-in are immutable queue inputs, separate from collection results.
    lineage_snapshot: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON)
    lineage_result: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON)
    runtime_lineage_result: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON)
    sql_warehouse_result: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON)

    def __init__(self, **kwargs: object) -> None:
        # Unsaved jobs expose the same progress defaults as persisted queue rows.
        for key, value in {
            "job_kind": "sync",
            "containers_discovered": 0,
            "containers_excluded": 0,
            "domain_conflicts": 0,
            "domain_changes": 0,
        }.items():
            kwargs.setdefault(key, value)
        super().__init__(**kwargs)

    __tablename__ = "source_system_sync_run"
    __table_args__ = (
        UniqueConstraint("id", "source_system_id", name="uq_sync_run_source"),
        UniqueConstraint("source_system_id", "request_key", name="uq_sync_request_key"),
        Index("ix_sync_source_queue", "source_system_id", "status", "id"),
        Index(
            "ix_sync_queued_equivalence",
            "source_system_id",
            "coalescing_digest",
            "id",
            postgresql_where=text("status = 'queued' AND started_at IS NULL"),
        ),
        UniqueConstraint(
            "source_system_id",
            "job_kind",
            "external_batch_id",
            name="uq_sync_run_external_batch",
        ),
        CheckConstraint(QUALITY_METRICS_CONSTRAINT, name="ck_sync_run_quality_metrics"),
        ForeignKeyConstraint(
            ["scan_policy_id", "source_system_id"],
            ["source_scan_policy.id", "source_scan_policy.source_system_id"],
            name="fk_sync_run_scan_policy",
            ondelete="RESTRICT",
        ),
        Index(
            "ix_source_system_sync_run_source_system_created_at",
            "source_system_id",
            "created_at",
        ),
        Index("ix_source_system_sync_run_status", "status"),
        Index("ix_sync_run_status_lease", "status", "lease_expires_at"),
        Index("ix_source_system_sync_run_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source_system_id: Mapped[int] = mapped_column(
        ForeignKey(
            "source_system.id",
            name="fk_source_system_sync_run_source_system",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    trigger_type: Mapped[SourceSystemSyncTriggerType] = mapped_column(
        Enum(
            "manual",
            "scheduled",
            "api",
            name="source_system_sync_trigger_type",
            validate_strings=True,
        ),
        nullable=False,
    )
    status: Mapped[SourceSystemSyncStatus] = mapped_column(
        Enum(
            "queued",
            "running",
            "succeeded",
            "partially_succeeded",
            "failed",
            "cancelled",
            name="source_system_sync_status",
            validate_strings=True,
        ),
        nullable=False,
        default="queued",
        server_default="queued",
    )
    # Requests retain their caller and original intent even after execution expands scope evidence.
    request_key: Mapped[str | None] = mapped_column(String(200, collation="C"))
    request_digest: Mapped[str | None] = mapped_column(String(64, collation="C"))
    requested_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", name="fk_sync_request_user", ondelete="RESTRICT")
    )
    # Job kind separates name inventory from metadata import while reusing durable execution.
    job_kind: Mapped[str] = mapped_column(
        String(20), default="sync", server_default="sync"
    )
    # The queue captures grants and group versions before any worker starts.
    mapping_snapshot: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON)
    scan_policy_id: Mapped[int | None] = mapped_column(Integer)
    containers_discovered: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0"
    )
    containers_excluded: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0"
    )
    domain_conflicts: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0"
    )
    domain_changes: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    scope_json: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(PRECISE_DATETIME, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(
        PRECISE_DATETIME, nullable=True
    )
    heartbeat_at: Mapped[datetime | None] = mapped_column(
        PRECISE_DATETIME, nullable=True
    )
    assets_discovered: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    assets_created: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    assets_updated: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    assets_unchanged: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    relationships_created: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    attributes_updated: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    assets_marked_missing: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    databases_discovered: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    schemas_discovered: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # Document datasets retain separate counters instead of being mislabeled as relational tables/columns.
    collections_discovered: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    fields_discovered: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    tables_discovered: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    views_discovered: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    columns_discovered: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    source_system: Mapped[SourceSystem] = relationship(foreign_keys=[source_system_id])


class SourceScanSubmission(Base):
    """One caller's durable intention, even when several intentions share queued work."""

    __tablename__ = "source_scan_submission"
    __table_args__ = (
        UniqueConstraint("key_namespace", "key_sha256", name="uq_scan_submission_key"),
        Index("ix_scan_submission_run", "run_id", "id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    source_system_id: Mapped[int]
    # Retry tombstones survive explicit Source/history deletion without retaining execution ownership.
    run_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "source_system_sync_run.id",
            ondelete="SET NULL",
            name="fk_scan_submission_run",
        )
    )
    application_request_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "application_catalog_scan_request.id",
            ondelete="RESTRICT",
            name="fk_scan_submission_application",
        )
    )
    origin: Mapped[str] = mapped_column(String(20))
    requested_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    application_id: Mapped[int | None] = mapped_column(Integer)
    credential_id: Mapped[int | None] = mapped_column(Integer)
    key_namespace: Mapped[str] = mapped_column(String(100, collation="C"))
    key_sha256: Mapped[str | None] = mapped_column(String(64, collation="C"))
    request_digest: Mapped[str] = mapped_column(String(64, collation="C"))
    equivalence_digest: Mapped[str] = mapped_column(String(64, collation="C"))
    requested_scope: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON)
    coalesced: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=false()
    )
