"""Logged Unity discovery evidence, separate from authoritative Marketplace Assets."""

from datetime import datetime

from pydantic import JsonValue
from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    cast,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database.base import Base
from app.core.database.types import JSON


class StagedDiscovery(Base):
    # A run pins its execution path and input contract across worker ownership generations.
    __tablename__ = "source_staged_discovery"
    run_id: Mapped[int] = mapped_column(
        ForeignKey("source_system_sync_run.id", ondelete="CASCADE"), primary_key=True
    )
    source_id: Mapped[int] = mapped_column(
        ForeignKey("source_system.id", ondelete="CASCADE"), index=True
    )
    input_hash: Mapped[str] = mapped_column(String(64, collation="C"))
    # Global validation freezes one enumeration input and checkpoints bounded work before acceptance.
    validation: Mapped[dict[str, JsonValue]] = mapped_column(
        JSON, default=dict, server_default=text("'{}'::jsonb")
    )
    # Comparison checkpoints and results are provisional; Asset replay keeps its independent cursor.
    comparison: Mapped[dict[str, JsonValue]] = mapped_column(
        JSON, default=dict, server_default=text("'{}'::jsonb")
    )
    # Accepted-generation finalization checkpoints remain separate from provisional comparison.
    finalization: Mapped[dict[str, JsonValue]] = mapped_column(
        JSON, default=dict, server_default=text("'{}'::jsonb")
    )
    # Parent scheduling and request budgets share the accepted run, never a second inventory.
    dispatch: Mapped[dict[str, JsonValue]] = mapped_column(
        JSON, default=dict, server_default=text("'{}'::jsonb")
    )
    scope: Mapped[dict[str, JsonValue]] = mapped_column(JSON)
    epoch: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    phase: Mapped[str] = mapped_column(
        String(24, collation="C"), default="discovery", server_default="discovery"
    )
    observation_cursor: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default="0"
    )
    enumeration_cursor: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default="0"
    )
    lineage_done: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    bytes_reserved: Mapped[int] = mapped_column(
        BigInteger, default=0, server_default="0"
    )
    attempts: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    replays: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    pages: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    populations: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    __table_args__ = (Index("ix_staged_discovery_cleanup", "phase", "updated_at"),)


class StagedPopulation(Base):
    # Each namespace listing owns an independent continuation checkpoint within the run's current epoch.
    __tablename__ = "source_staged_population"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("source_staged_discovery.run_id", ondelete="CASCADE")
    )
    epoch: Mapped[int] = mapped_column(Integer)
    key: Mapped[str] = mapped_column(String(64, collation="C"))
    operation: Mapped[str] = mapped_column(String(12, collation="C"))
    catalog: Mapped[str | None] = mapped_column(Text(collation="C"))
    schema_name: Mapped[str | None] = mapped_column(Text(collation="C"))
    locator: Mapped[str | None] = mapped_column(Text(collation="C"))
    kinds: Mapped[list[str]] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(
        String(24, collation="C"), default="pending", server_default="pending"
    )
    diagnostic: Mapped[str | None] = mapped_column(String(64, collation="C"))
    token_ciphertext: Mapped[str | None] = mapped_column(Text(collation="C"))
    next_page: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    __table_args__ = (
        UniqueConstraint("run_id", "epoch", "key", name="uq_staged_population_key"),
        Index("ix_staged_population_pending", "run_id", "epoch", "status", "id"),
        Index(
            "ix_staged_population_catalog",
            "run_id",
            "epoch",
            func.md5(catalog),
            "status",
            "id",
        ),
        # Accepted namespace proofs must not walk every population for each absent Asset.
        Index(
            "ix_staged_population_locator_lookup", "run_id", "epoch", func.md5(locator)
        ),
    )


class StagedPage(Base):
    # Receipt and checkpoint commit together, so an ambiguous acknowledgment can be recognized as replay.
    __tablename__ = "source_staged_page"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("source_staged_discovery.run_id", ondelete="CASCADE"), index=True
    )
    population_id: Mapped[int] = mapped_column(
        ForeignKey("source_staged_population.id", ondelete="CASCADE")
    )
    epoch: Mapped[int] = mapped_column(Integer)
    ordinal: Mapped[int] = mapped_column(Integer)
    request_hash: Mapped[str] = mapped_column(String(64, collation="C"))
    content_hash: Mapped[str] = mapped_column(String(64, collation="C"))
    observed: Mapped[int] = mapped_column(Integer)
    replayed: Mapped[int] = mapped_column(Integer)
    lineage: Mapped[dict[str, JsonValue]] = mapped_column(
        JSON, default=dict, server_default=text("'{}'::jsonb")
    )
    __table_args__ = (
        UniqueConstraint("population_id", "ordinal", name="uq_staged_page_ordinal"),
        Index("ix_staged_page_token", "population_id", "request_hash"),
        Index("ix_staged_page_lineage", "lineage", postgresql_using="gin"),
    )


class StagedObservation(Base):
    # Distinct versions remain durable; only exact content replay can share a canonical observation.
    __tablename__ = "source_staged_observation"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("source_staged_discovery.run_id", ondelete="CASCADE")
    )
    source_id: Mapped[int] = mapped_column(
        ForeignKey("source_system.id", ondelete="CASCADE")
    )
    epoch: Mapped[int] = mapped_column(Integer)
    page_id: Mapped[int] = mapped_column(
        ForeignKey("source_staged_page.id", ondelete="CASCADE")
    )
    identity_key: Mapped[str] = mapped_column(String(64, collation="C"))
    provider_identity: Mapped[str | None] = mapped_column(Text(collation="C"))
    locator_key: Mapped[str] = mapped_column(String(64, collation="C"))
    locator: Mapped[str] = mapped_column(Text(collation="C"))
    parent_locator: Mapped[str | None] = mapped_column(Text(collation="C"))
    parent_identity: Mapped[str | None] = mapped_column(Text(collation="C"))
    object_type: Mapped[str] = mapped_column(String(32, collation="C"))
    payload_hash: Mapped[str] = mapped_column(String(64, collation="C"))
    payload: Mapped[dict[str, JsonValue]] = mapped_column(JSON)
    availability: Mapped[list[str]] = mapped_column(JSON)
    lineage: Mapped[dict[str, JsonValue]] = mapped_column(JSON)
    __table_args__ = (
        UniqueConstraint(
            "run_id",
            "epoch",
            "identity_key",
            "payload_hash",
            name="uq_staged_observation_version",
        ),
        # Complete-key streams retain their group boundary even for hot keys spanning many validation units.
        Index(
            "ix_staged_validation_identity",
            cast(run_id, BigInteger),
            "epoch",
            "identity_key",
            "id",
        ),
        Index(
            "ix_staged_validation_locator",
            cast(run_id, BigInteger),
            "epoch",
            "locator_key",
            "id",
        ),
        # Discovery point probes must stay selective before a new run appears in table statistics.
        Index("ix_staged_observation_parent_point", "locator_key", run_id + 0, "epoch"),
        Index(
            "ix_staged_observation_version_point", "identity_key", run_id + 0, "epoch"
        ),
        Index("ix_staged_observation_replay", "run_id", "epoch", "id"),
        # Retiring a page checks its observations without scanning other retained generations.
        Index("ix_staged_observation_page", "page_id"),
        Index("ix_staged_observation_locator", "run_id", "epoch", "locator_key"),
        # Absence checks use fixed-size digests with exact rechecks for long, case-sensitive provider names.
        Index(
            "ix_staged_observation_locator_lookup", "run_id", "epoch", func.md5(locator)
        ),
        Index(
            "ix_staged_observation_identity_lookup",
            "run_id",
            "epoch",
            func.md5(provider_identity),
        ),
    )


class StagedConflict(Base):
    # Identity conflicts are independent evidence, never silently resolved by last-writer-wins application.
    __tablename__ = "source_staged_conflict"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("source_staged_discovery.run_id", ondelete="CASCADE")
    )
    epoch: Mapped[int] = mapped_column(Integer)
    key: Mapped[str] = mapped_column(String(64, collation="C"))
    reason: Mapped[str] = mapped_column(String(32, collation="C"))
    locator: Mapped[str | None] = mapped_column(Text(collation="C"))
    payload: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON)
    __table_args__ = (
        UniqueConstraint("run_id", "epoch", "key", name="uq_staged_conflict_key"),
    )


class StagedChange(Base):
    # Derived results extend the existing durable staging, never authorize Asset writes or certify live authority.
    __tablename__ = "source_staged_change"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("source_staged_discovery.run_id", ondelete="CASCADE")
    )
    epoch: Mapped[int] = mapped_column(Integer)
    key: Mapped[str] = mapped_column(String(80, collation="C"))
    observation_id: Mapped[int | None] = mapped_column(
        ForeignKey("source_staged_observation.id", ondelete="CASCADE")
    )
    # IDs are historical comparison evidence and deliberately survive later target deletion.
    matched_asset_id: Mapped[int | None] = mapped_column(Integer)
    applied_asset_id: Mapped[int | None] = mapped_column(Integer)
    resolved_identity: Mapped[str | None] = mapped_column(Text(collation="C"))
    locator: Mapped[str] = mapped_column(Text(collation="C"))
    category: Mapped[str] = mapped_column(String(32, collation="C"))
    reason: Mapped[str] = mapped_column(String(64, collation="C"))
    fingerprint_version: Mapped[int] = mapped_column(Integer)
    source_fingerprint: Mapped[str | None] = mapped_column(String(64, collation="C"))
    application_before: Mapped[str | None] = mapped_column(String(64, collation="C"))
    application_after: Mapped[str | None] = mapped_column(String(64, collation="C"))
    facts: Mapped[dict[str, JsonValue]] = mapped_column(JSON)
    target_state: Mapped[dict[str, JsonValue]] = mapped_column(JSON)
    verified: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    __table_args__ = (
        UniqueConstraint("run_id", "epoch", "key", name="uq_staged_change_key"),
        Index("ix_staged_change_locator", "run_id", "epoch", "locator"),
        Index("ix_staged_change_target", "run_id", "epoch", "matched_asset_id"),
        # Accepted target probes and duplicate-target validation must not traverse new/withheld NULL targets.
        Index(
            "ix_staged_change_accepted_targets",
            run_id + 0,
            "epoch",
            "matched_asset_id",
            "id",
            postgresql_where=text(
                "matched_asset_id IS NOT NULL AND observation_id IS NOT NULL AND category<>'withheld'"
            ),
        ),
        # Completion probes inspect only unresolved or missing claims, never all successfully applied payloads.
        Index(
            "ix_staged_change_unapplied",
            "run_id",
            "epoch",
            "id",
            postgresql_where=text(
                "category NOT IN ('withheld','potentially_missing') AND applied_asset_id IS NULL"
            ),
        ),
        Index(
            "ix_staged_change_unverified",
            "run_id",
            "epoch",
            "id",
            postgresql_where=text(
                "category NOT IN ('withheld','potentially_missing') AND verified IS FALSE"
            ),
        ),
        Index(
            "ix_staged_change_missing",
            "run_id",
            "epoch",
            "id",
            postgresql_where=text("category='potentially_missing'"),
        ),
        # Missing verification orders immutable candidate keys, independent of fresh run cardinality estimates.
        Index(
            "ix_staged_missing_claim_key",
            run_id + 0,
            "epoch",
            "key",
            postgresql_where=text("category='potentially_missing'"),
        ),
        # Compact coverage and target-invalidation probes avoid whole-run pending indexes.
        Index(
            "ix_staged_change_withheld",
            "run_id",
            "epoch",
            "locator",
            "id",
            postgresql_where=text("category='withheld'"),
        ),
        Index(
            "ix_staged_missing_asset",
            "matched_asset_id",
            "run_id",
            "epoch",
            postgresql_where=text("category='potentially_missing'"),
        ),
        Index("ix_staged_change_history", "applied_asset_id", "id"),
        # Observation retention must not scan every other run's change set for each cascading FK check.
        Index("ix_staged_change_observation", "observation_id"),
        # Each accepted observation has one canonical assertion; isolate point lookup from misleading per-run estimates.
        Index(
            "uq_staged_observation_claim",
            observation_id + 0,
            unique=True,
            postgresql_where=text(
                "observation_id IS NOT NULL AND key=('o:'||observation_id::text) COLLATE \"C\""
            ),
        ),
    )


class StagedFinalizationReceipt(Base):
    # Effects and pending downstream work share the accepted epoch and survive worker takeover.
    __tablename__ = "source_staged_finalization_receipt"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("source_system_sync_run.id", ondelete="CASCADE")
    )
    epoch: Mapped[int] = mapped_column(Integer)
    stage: Mapped[str] = mapped_column(String(32, collation="C"))
    key: Mapped[str] = mapped_column(String(96, collation="C"))
    done: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    payload: Mapped[dict[str, JsonValue]] = mapped_column(
        JSON, default=dict, server_default=text("'{}'::jsonb")
    )
    __table_args__ = (
        UniqueConstraint(
            "run_id", "epoch", "stage", "key", name="uq_staged_finalization_receipt"
        ),
        Index(
            "ix_staged_enumeration_locator",
            text("md5(payload #>> '{enumeration,container_identity}'::text[])"),
            text("run_id + 0"),
            "epoch",
            "id",
            postgresql_where=text("stage = 'application_enumeration'"),
        ),
        Index(
            "ix_staged_receipt_cleanup",
            "run_id",
            "id",
            postgresql_where=text("stage <> 'application_enumeration'"),
        ),
        Index(
            "ix_staged_finalization_pending", "run_id", "epoch", "stage", "done", "id"
        ),
    )


class StagedCatalogWork(Base):
    # A pinned catalog schedules bounded page quanta against the existing population checkpoints.
    __tablename__ = "source_staged_catalog_work"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("source_staged_discovery.run_id", ondelete="CASCADE")
    )
    source_id: Mapped[int] = mapped_column(
        ForeignKey("source_system.id", ondelete="CASCADE")
    )
    epoch: Mapped[int] = mapped_column(Integer)
    catalog_key: Mapped[str] = mapped_column(String(64, collation="C"))
    catalog: Mapped[str] = mapped_column(Text(collation="C"))
    status: Mapped[str] = mapped_column(
        String(24, collation="C"), default="queued", server_default="queued"
    )
    attempt: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    token: Mapped[str | None] = mapped_column(String(36, collation="C"))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime)
    diagnostic: Mapped[str | None] = mapped_column(String(64, collation="C"))
    __table_args__ = (
        UniqueConstraint(
            "run_id", "epoch", "catalog_key", name="uq_staged_catalog_work"
        ),
        Index("ix_staged_catalog_claim", "status", "updated_at", "id"),
        Index("ix_staged_catalog_run", "run_id", "epoch", "status"),
        Index("ix_staged_catalog_source", "source_id", "status", "lease_expires_at"),
    )


class UnityProviderQuota(Base):
    # Registrations sharing a normalized endpoint share a conservative request budget and cooldown.
    __tablename__ = "unity_provider_quota"
    key: Mapped[str] = mapped_column(String(64, collation="C"), primary_key=True)
    next_request_at: Mapped[datetime | None] = mapped_column(DateTime)
    cooldown_until: Mapped[datetime | None] = mapped_column(DateTime)
    requests: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
