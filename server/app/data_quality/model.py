from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Literal

from pydantic import JsonValue
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Computed,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database.base import Base
from app.core.database.types import JSON, SensitiveString, String, Text

if TYPE_CHECKING:
    from app.assets.model import Asset
    from app.business_rules.model import BusinessRuleDataQualityCheck

DataQualityCheckSeverity = Literal["low", "medium", "high", "critical"]
DataQualityCheckStatus = Literal["active", "inactive", "deprecated"]
DataQualityExecutionStatus = Literal["running", "completed", "failed", "cancelled"]
DataQualityResultOutcome = Literal["pass", "warn", "fail", "error"]
DataQualityRecordStatus = Literal["current", "archived"]
DataQualityRagStatus = Literal["green", "amber", "red", "unknown"]
DataQualityExecutionKind = Literal["unspecified", "reported_run", "observation"]


class DataQualityCheck(Base):
    """A provider-backed or locally defined quality rule for one Data Asset."""

    __tablename__ = "data_quality_check"
    __table_args__ = (
        UniqueConstraint(
            "asset_id",
            "provider",
            "external_instance_key",
            "external_check_id",
            name="uq_dq_check_external_identity",
        ),
        Index("ix_dq_check_asset_status", "asset_id", "status"),
        CheckConstraint("weight > 0", name="ck_dq_check_positive_weight"),
        CheckConstraint(
            "freshness_interval_hours IS NULL OR freshness_interval_hours > 0",
            name="ck_dq_check_positive_freshness",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    asset_id: Mapped[int] = mapped_column(
        ForeignKey("asset.id", name="fk_dq_check_asset", ondelete="RESTRICT"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    check_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    provider: Mapped[str] = mapped_column(
        String(50), nullable=False, default="soda", server_default="soda"
    )
    external_instance: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Normalize a missing instance while NULL external IDs keep local checks distinct.
    external_instance_key: Mapped[str] = mapped_column(
        String(255),
        Computed("COALESCE(external_instance, '')", persisted=True),
        nullable=False,
    )
    external_check_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    external_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    definition: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Provider context complements, rather than replaces, the authoritative physical Asset.
    scope_json: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON)
    provider_metadata_json: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON)
    provider_updated_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_observed_evaluation_status: Mapped[str | None] = mapped_column(String(100))
    severity: Mapped[DataQualityCheckSeverity] = mapped_column(
        Enum(
            "low",
            "medium",
            "high",
            "critical",
            name="data_quality_check_severity",
            validate_strings=True,
        ),
        nullable=False,
        default="medium",
        server_default="medium",
    )
    weight: Mapped[Decimal] = mapped_column(
        Numeric(6, 2),
        nullable=False,
        default=Decimal("1.00"),
        server_default="1.00",
    )
    freshness_interval_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[DataQualityCheckStatus] = mapped_column(
        Enum(
            "active",
            "inactive",
            "deprecated",
            name="data_quality_check_status",
            validate_strings=True,
        ),
        nullable=False,
        default="active",
        server_default="active",
    )

    asset: Mapped["Asset"] = relationship(back_populates="data_quality_checks")
    results: Mapped[list["DataQualityResult"]] = relationship(
        back_populates="check", passive_deletes="all"
    )
    # Rule evidence links preserve this Check's existing ownership by one physical Asset.
    business_rule_links: Mapped[list["BusinessRuleDataQualityCheck"]] = relationship(
        back_populates="data_quality_check",
        passive_deletes="all",
        lazy="raise",
    )


class DataQualityExecution(Base):
    """One preserved run of checks, whether started locally or by a provider."""

    __tablename__ = "data_quality_execution"
    __table_args__ = (
        UniqueConstraint(
            "provider",
            "external_instance_key",
            "external_execution_id",
            name="uq_dq_execution_external_identity",
        ),
        Index("ix_dq_execution_status_started_at", "execution_status", "started_at"),
        CheckConstraint(
            "execution_kind IN ('unspecified', 'reported_run', 'observation')",
            name="ck_dq_execution_kind",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(
        String(50), nullable=False, default="soda", server_default="soda"
    )
    external_instance: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Normalize missing instances so external execution IDs remain idempotent.
    external_instance_key: Mapped[str] = mapped_column(
        String(255),
        Computed("COALESCE(external_instance, '')", persisted=True),
        nullable=False,
    )
    external_execution_id: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    execution_status: Mapped[DataQualityExecutionStatus] = mapped_column(
        Enum(
            "running",
            "completed",
            "failed",
            "cancelled",
            name="data_quality_execution_status",
            validate_strings=True,
        ),
        nullable=False,
    )
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Legacy runs remain unclassified; collecting observations does not prove a provider run.
    execution_kind: Mapped[DataQualityExecutionKind] = mapped_column(
        String(20), nullable=False, default="unspecified", server_default="unspecified"
    )
    provider_status: Mapped[str | None] = mapped_column(String(100))
    external_url: Mapped[str | None] = mapped_column(String(2048))
    provider_metadata_json: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON)

    results: Mapped[list["DataQualityResult"]] = relationship(
        back_populates="execution", passive_deletes="all"
    )


class DataQualityResult(Base):
    """An immutable check outcome recorded within one execution."""

    __tablename__ = "data_quality_result"
    __table_args__ = (
        UniqueConstraint(
            "execution_id", "check_id", name="uq_dq_result_execution_check"
        ),
        UniqueConstraint("current_check_id", name="uq_dq_result_current_check"),
        UniqueConstraint(
            "check_id", "external_result_id", name="uq_dq_result_external_identity"
        ),
        Index("ix_dq_result_ingestion_run", "ingestion_run_id"),
        Index("ix_dq_result_check_history", "check_id", "executed_at"),
        Index("ix_dq_result_record_status_executed", "record_status", "executed_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    check_id: Mapped[int] = mapped_column(
        ForeignKey(
            "data_quality_check.id", name="fk_dq_result_check", ondelete="RESTRICT"
        ),
        nullable=False,
    )
    execution_id: Mapped[int] = mapped_column(
        ForeignKey(
            "data_quality_execution.id",
            name="fk_dq_result_execution",
            ondelete="RESTRICT",
        ),
        nullable=False,
    )
    outcome: Mapped[DataQualityResultOutcome] = mapped_column(
        Enum(
            "pass",
            "warn",
            "fail",
            "error",
            name="data_quality_result_outcome",
            validate_strings=True,
        ),
        nullable=False,
    )
    record_status: Mapped[DataQualityRecordStatus] = mapped_column(
        Enum(
            "current",
            "archived",
            name="data_quality_record_status",
            validate_strings=True,
        ),
        nullable=False,
    )
    # Archived rows yield NULL, letting MySQL's unique index retain unlimited history.
    current_check_id: Mapped[int | None] = mapped_column(
        Integer,
        Computed(
            "CASE WHEN record_status = 'current' THEN check_id ELSE NULL END",
            persisted=True,
        ),
        nullable=True,
    )
    measured_value: Mapped[Decimal | None] = mapped_column(
        Numeric(20, 6), nullable=True
    )
    measured_value_json: Mapped[object | None] = mapped_column(JSON, nullable=True)
    threshold_json: Mapped[object | None] = mapped_column(JSON, nullable=True)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    executed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    # Observation identity deduplicates evidence independently of collection batches.
    external_result_id: Mapped[str | None] = mapped_column(SensitiveString(255))
    provider_outcome: Mapped[str | None] = mapped_column(String(100))
    data_timestamp: Mapped[datetime | None] = mapped_column(DateTime)
    measured_unit: Mapped[str | None] = mapped_column(String(100))
    definition_snapshot: Mapped[str | None] = mapped_column(Text)
    scope_snapshot_json: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON)
    mapping_snapshot_json: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON)
    provider_metadata_json: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON)
    # Removing a producer's run history must not erase another source's retained quality evidence.
    ingestion_run_id: Mapped[int | None] = mapped_column(
        ForeignKey(
            "source_system_sync_run.id",
            name="fk_dq_result_ingestion_run",
            ondelete="SET NULL",
        )
    )

    check: Mapped[DataQualityCheck] = relationship(back_populates="results")
    execution: Mapped[DataQualityExecution] = relationship(back_populates="results")


class DataQualityAssessment(Base):
    """A historical per-Asset snapshot of the Data Quality assessment."""

    __tablename__ = "data_quality_assessment"
    __table_args__ = (
        UniqueConstraint("current_asset_id", name="uq_dq_assessment_current_asset"),
        Index("ix_dq_assessment_asset_history", "asset_id", "assessed_at"),
        Index("ix_dq_assessment_asset_status", "asset_id", "record_status"),
        CheckConstraint(
            "score IS NULL OR score BETWEEN 0 AND 100",
            name="ck_dq_assessment_score_range",
        ),
        CheckConstraint(
            "coverage BETWEEN 0 AND 100", name="ck_dq_assessment_coverage_range"
        ),
        CheckConstraint(
            "total_checks >= 0 AND passed_checks >= 0 AND warned_checks >= 0 "
            "AND failed_checks >= 0 AND error_checks >= 0 AND missing_checks >= 0",
            name="ck_dq_assessment_nonnegative_counts",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    asset_id: Mapped[int] = mapped_column(
        ForeignKey("asset.id", name="fk_dq_assessment_asset", ondelete="RESTRICT"),
        nullable=False,
    )
    score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    coverage: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    rag_status: Mapped[DataQualityRagStatus] = mapped_column(
        Enum(
            "green",
            "amber",
            "red",
            "unknown",
            name="data_quality_rag_status",
            validate_strings=True,
        ),
        nullable=False,
    )
    total_checks: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    passed_checks: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    warned_checks: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    failed_checks: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    error_checks: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    missing_checks: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )
    record_status: Mapped[DataQualityRecordStatus] = mapped_column(
        Enum(
            "current",
            "archived",
            name="data_quality_record_status",
            validate_strings=True,
        ),
        nullable=False,
    )
    # A nullable generated key enforces one current assessment without limiting history.
    current_asset_id: Mapped[int | None] = mapped_column(
        Integer,
        Computed(
            "CASE WHEN record_status = 'current' THEN asset_id ELSE NULL END",
            persisted=True,
        ),
        nullable=True,
    )
    evidence_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    policy_version: Mapped[str] = mapped_column(String(50), nullable=False)
    assessed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    asset: Mapped["Asset"] = relationship(back_populates="data_quality_assessments")
