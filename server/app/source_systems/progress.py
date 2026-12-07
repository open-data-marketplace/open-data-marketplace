"""Durable, bounded scan activity shared by independent API and worker processes."""

from datetime import UTC, datetime
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from sqlalchemy import inspect, select, text
from sqlalchemy.orm import Session, load_only, object_session
from sqlalchemy.orm.base import NO_VALUE

from app.connectors.models import DiscoveryBatch, ScanWorkProgress
from app.source_systems.access import (
    require_source_management,
    require_source_operation,
)
from app.source_systems.model import (
    SourceSystem,
    SourceSystemSyncRun,
    SourceSystemSyncStatus,
)
from app.source_systems.scan_performance import ScanPerformanceRead, read_performance
from app.source_systems.telemetry import coordination_metric, measure_scan
from app.unity_catalog.sync.scope_progress import ScanScopeProgress, ScopeProgressHead
from app.users.model import User

ACTIVITY_LIMIT = 100
ACTIVE_STATUSES = {"queued", "running"}
Phase = Literal[
    "queued",
    "preparing",
    "reading",
    "saving",
    "lineage",
    "reconciling",
    "completed",
    "failed",
    "cancelled",
]


class ScanActivity(BaseModel):
    """Sequence numbers remain stable when old entries leave the bounded history."""

    sequence: int = Field(ge=1)
    at: datetime
    phase: Phase
    level: Literal["info", "warning", "error"] = "info"
    message: str = Field(max_length=600)


class FinalizationProgress(BaseModel):
    # Compatible additive progress separates committed generation coverage from pending downstream outcomes.
    epoch: int = Field(ge=1)
    phase: str
    enumerated: bool
    identity_validated: bool
    applied: bool
    reconciled: bool
    coverage_completed: bool
    lineage_pending: bool
    compatibility_pending: bool
    required_complete: bool


class ScanActivityLog(BaseModel):
    sequence: int = 0
    phase: Phase = "queued"
    finalization: FinalizationProgress | None = None
    activities: list[ScanActivity] = Field(
        default_factory=list, max_length=ACTIVITY_LIMIT
    )


class IdentityValidationProgress(BaseModel):
    # Validation reports committed work, not fabricated Asset-import progress or an unproven denominator.
    input_id: str
    version: int
    epoch: int
    pass_name: str
    units: int
    identity_rows: int
    locator_rows: int
    conflicts: int
    retries: int
    complete: bool


class ReadinessVerificationProgress(BaseModel):
    # Only bounded display facts cross the API; lease digests, target IDs and internal cursors stay private.
    algorithm: int
    done: bool
    sequence: int
    pass_name: str
    observations: int
    positives: int
    withheld: int
    missing: int
    restarts: int
    pending: int
    blocked_reason: str | None = None


class CatalogDiscoveryProgress(BaseModel):
    # Counts have a known denominator only after root enumeration; no synthetic percentage is emitted.
    catalogs_pinned: bool
    total: int
    queued: int
    running: int
    complete: int
    partial_catalogs: float = Field(default=0, ge=0)
    failed: int
    revoked: int
    attempts: int
    unique_observations: int
    observation_versions: int
    replayed_observations: int
    requests: int
    phase: str
    validation: IdentityValidationProgress | None = None
    readiness: dict[str, ReadinessVerificationProgress] = Field(default_factory=dict)


class ScanProgressRead(ScanActivityLog):
    """Only display-safe state crosses the stream, never configuration or lease credentials."""

    model_config = ConfigDict(from_attributes=True)
    discovery: CatalogDiscoveryProgress | None = None
    work: ScanWorkProgress | None = None
    performance: ScanPerformanceRead | None = None
    current_scope: ScanScopeProgress | None = None
    scope_details_available: bool = False
    scope_revision: int = 0
    started_at: datetime | None = None
    completed_at: datetime | None = None
    run_id: int
    source_system_id: int
    status: SourceSystemSyncStatus
    job_kind: str = "sync"
    quality_metrics_json: dict[str, int] | None = None
    assets_discovered: int
    assets_created: int
    assets_updated: int
    assets_unchanged: int
    relationships_created: int
    assets_marked_missing: int
    error_code: str | None
    error_message: str | None


def record_scan_work(run: SourceSystemSyncRun, work: ScanWorkProgress) -> None:
    # Publish the snapshot in the transaction that owns the corresponding work.
    run.progress_json = {
        **(run.progress_json or {}),
        "work": work.model_dump(mode="json"),
    }


def record_discovery_work(run: SourceSystemSyncRun, batch: DiscoveryBatch) -> None:
    # Count committed metadata records independently of their import outcomes.
    if batch.work is not None:
        record_scan_work(run, batch.work)
        return
    raw = (run.progress_json or {}).get("work")
    if raw is None:
        return
    work = ScanWorkProgress.model_validate(raw)
    kinds = {
        "tables": {"table"},
        "views": {"view"},
        "relations": {"table", "view"},
        "collections": {"collection"},
        "datasets": {"collection", "view"},
        "observations": set(),
    }[work.unit]
    completed = work.completed + sum(
        item.asset_type_code in kinds for item in batch.assets
    )
    if completed != work.completed:
        # Mutable provider inventories can grow between listing and discovery.
        record_scan_work(run, work.model_copy(update={"completed": completed}))


def record_activity(
    run: SourceSystemSyncRun,
    phase: Phase,
    message: str,
    *,
    level: Literal["info", "warning", "error"] = "info",
    force: bool = False,
) -> bool:
    """Coalesce display-only repetition; durable counters and receipts always belong to the caller's safe unit."""
    db = object_session(run)
    if db is not None and run.status not in ACTIVE_STATUSES:
        from app.source_systems.scope_history import finish_scope_history

        finish_scope_history(db, run)
    lease = db.info.get("scan_lease") if db is not None else None
    if (
        db is not None
        and getattr(lease, "staged", False)
        and not force
        and level == "info"
        and phase in {"reading", "saving", "reconciling"}
    ):
        from app.core.config import unity_staging_settings

        head = db.info.get("scan_progress_head")
        if head is None:
            loaded = inspect(run).attrs.progress_json.loaded_value
            if loaded is not NO_VALUE:
                old = loaded or {}
                entries = old.get("activities") or []
                head = (old.get("phase"), entries[-1].get("at") if entries else None)
            else:
                head = tuple(
                    db.execute(
                        text(
                            "SELECT progress_json->>'phase',progress_json#>>'{activities,-1,at}' FROM source_system_sync_run WHERE id=:id"
                        ),
                        {"id": run.id},
                    ).one()
                )
            db.info["scan_progress_head"] = head
        old_phase, old_at = head
        if old_phase == phase and isinstance(old_at, str):
            try:
                observed = datetime.fromisoformat(
                    old_at.replace("Z", "+00:00")
                ).replace(tzinfo=None)
                now = db.info.get("scan_database_now") or datetime.now(UTC).replace(
                    tzinfo=None
                )
                elapsed = (now - observed).total_seconds()
                if 0 <= elapsed < unity_staging_settings().progress_seconds:
                    coordination_metric("progress_coalesced")
                    return False
            except ValueError:
                pass
    log = ScanActivityLog.model_validate(run.progress_json or {})
    entry = ScanActivity(
        sequence=log.sequence + 1,
        at=(
            db.info["scan_database_now"].replace(tzinfo=UTC)
            if db is not None
            and getattr(lease, "staged", False)
            and "scan_database_now" in db.info
            else datetime.now(UTC)
        ),
        phase=phase,
        level=level,
        message=message,
    )
    log = ScanActivityLog(
        sequence=entry.sequence,
        phase=phase,
        finalization=log.finalization,
        activities=[*log.activities, entry][-ACTIVITY_LIMIT:],
    )
    run.progress_json = {**(run.progress_json or {}), **log.model_dump(mode="json")}
    if db is not None:
        db.info["scan_progress_head"] = (phase, entry.at.isoformat())
    return True


def _read_progress(
    system_id: int, run_id: int, db: Session, user: User
) -> ScanProgressRead:
    """Recheck current source-management authority, including on every stream observation."""
    source = db.get(SourceSystem, system_id)
    if source is None:
        raise HTTPException(404, "Source system not found")
    require_source_operation(db, user, source)
    run = db.scalar(
        select(SourceSystemSyncRun)
        .where(
            SourceSystemSyncRun.id == run_id,
            SourceSystemSyncRun.source_system_id == system_id,
        )
        .options(
            load_only(
                SourceSystemSyncRun.id,
                SourceSystemSyncRun.source_system_id,
                SourceSystemSyncRun.status,
                SourceSystemSyncRun.job_kind,
                SourceSystemSyncRun.quality_metrics_json,
                SourceSystemSyncRun.progress_json,
                SourceSystemSyncRun.performance_settings,
                SourceSystemSyncRun.created_at,
                SourceSystemSyncRun.started_at,
                SourceSystemSyncRun.completed_at,
                SourceSystemSyncRun.assets_discovered,
                SourceSystemSyncRun.assets_created,
                SourceSystemSyncRun.assets_updated,
                SourceSystemSyncRun.assets_unchanged,
                SourceSystemSyncRun.relationships_created,
                SourceSystemSyncRun.assets_marked_missing,
                SourceSystemSyncRun.error_code,
            )
        )
    )
    if run is None:
        raise HTTPException(404, "Sync run not found")
    log = ScanActivityLog.model_validate(run.progress_json or {})
    # Historical/recovered jobs can have no activity; the durable status still wins.
    if run.status not in ACTIVE_STATUSES:
        log.phase = (
            "failed"
            if run.status == "failed"
            else "cancelled"
            if run.status == "cancelled"
            else "completed"
        )
    elif run.status == "running" and log.phase == "queued":
        log.phase = "reading"
    scope_head = ScopeProgressHead.model_validate(run.progress_json or {})
    work = (run.progress_json or {}).get("work")
    return ScanProgressRead(
        **log.model_dump(),
        work=ScanWorkProgress.model_validate(work) if work is not None else None,
        current_scope=scope_head.current_scope
        if run.status in ACTIVE_STATUSES
        else None,
        scope_details_available=scope_head.scope_details_available,
        scope_revision=scope_head.scope_revision,
        started_at=run.started_at.replace(tzinfo=UTC) if run.started_at else None,
        completed_at=run.completed_at.replace(tzinfo=UTC) if run.completed_at else None,
        discovery=catalog_progress(db, run.id),
        run_id=run.id,
        source_system_id=system_id,
        performance=read_performance(db, run)
        if run.performance_settings is not None
        else None,
        status=run.status,
        job_kind=run.job_kind,
        quality_metrics_json=TypeAdapter(dict[str, int]).validate_python(
            run.quality_metrics_json, strict=True
        )
        if run.quality_metrics_json is not None
        else None,
        assets_discovered=run.assets_discovered,
        assets_created=run.assets_created,
        assets_updated=run.assets_updated,
        assets_unchanged=run.assets_unchanged,
        relationships_created=run.relationships_created,
        assets_marked_missing=run.assets_marked_missing,
        error_code=run.error_code,
        # Never copy exception/provider text into operational activity or the stream.
        error_message=(
            "Scan failed. Review scan history for diagnostics."
            if run.status == "failed"
            else "Some metadata could not be collected. Review scan history."
            if run.status == "partially_succeeded"
            else None
        ),
    )


def cancel_scan(
    system_id: int, run_id: int, db: Session, user: User
) -> ScanProgressRead:
    # Cancellation uses the same source-first lock as every stage/application commit and preserves evidence.
    from app.audit.scan_activity import scan_activity
    from app.source_systems.execution_lease import database_now
    from app.source_systems.scan_logging import emit_scan, scan_identity
    from app.unity_catalog.sync.concurrency import revoke_children

    source = db.scalar(
        select(SourceSystem)
        .where(SourceSystem.id == system_id)
        .with_for_update(of=SourceSystem)
    )
    if source is None:
        raise HTTPException(404, "Source system not found")
    require_source_management(db, user, source)
    run = db.scalar(
        select(SourceSystemSyncRun)
        .where(
            SourceSystemSyncRun.id == run_id,
            SourceSystemSyncRun.source_system_id == system_id,
        )
        .with_for_update()
    )
    if run is None:
        raise HTTPException(404, "Sync run not found")
    cancelled = None
    with scan_activity(db):
        if run.status in ACTIVE_STATUSES:
            # Cancelling an unstarted queued request must not fence the earlier running scan.
            if run.started_at is not None:
                source.execution_generation += 1
            revoke_children(db, run.id)
            from app.source_systems.scan_history import (
                add_diagnostic,
                ensure_scan_operation,
            )

            add_diagnostic(
                db, ensure_scan_operation(db, run), "execution", "warning", "cancelled"
            )
            run.status, run.error_code = "cancelled", "user_cancelled"
            run.inventory_complete = False
            run.lease_token = run.lease_expires_at = None
            run.completed_at = run.heartbeat_at = database_now(db)
            record_activity(
                run,
                "cancelled",
                "Scan cancelled. Committed metadata and recoverable evidence are retained.",
            )
            from app.external_applications.scan_service import finish_receipt

            finish_receipt(db, run)
            cancelled = scan_identity(run)
        db.commit()
    if cancelled is not None:
        emit_scan(
            "scan.interrupted",
            status="cancelled",
            reason_code="user_cancelled",
            **cancelled,
        )
    return read_progress(system_id, run_id, db, user)


def catalog_progress(db: Session, run_id: int) -> CatalogDiscoveryProgress | None:
    # Aggregation stays in PostgreSQL and is bounded by the existing stage indexes, independent of UI replicas.
    from sqlalchemy import Float, case, cast, func, true

    from app.unity_catalog.sync.staging_model import (
        StagedCatalogWork,
        StagedDiscovery,
        StagedPopulation,
    )

    state = db.scalars(
        select(StagedDiscovery)
        .where(StagedDiscovery.run_id == run_id)
        .options(
            load_only(
                StagedDiscovery.run_id,
                StagedDiscovery.epoch,
                StagedDiscovery.dispatch,
                StagedDiscovery.replays,
                StagedDiscovery.phase,
                StagedDiscovery.validation,
                StagedDiscovery.comparison,
            )
        )
    ).one_or_none()
    if state is None or not state.dispatch.get("enabled"):
        return None
    # A catalog earns schema credit only after its full schema list has committed.
    # Each eligible schema has one durable table-listing checkpoint, including empty schemas.
    work = StagedCatalogWork
    population = StagedPopulation
    schemas = (
        select(
            func.count()
            .filter(population.operation == "tables", population.status != "excluded")
            .label("total"),
            func.count()
            .filter(
                population.operation == "tables",
                population.status.in_(("complete", "not_requested")),
            )
            .label("complete"),
            func.bool_or(
                (population.operation == "schemas") & (population.status == "complete")
            ).label("pinned"),
        )
        .where(
            work.status != "complete",
            population.run_id == work.run_id,
            population.epoch == work.epoch,
            func.md5(population.catalog) == func.md5(work.catalog),
            population.catalog == work.catalog,
        )
        .correlate(work)
        .lateral()
    )
    rows = db.execute(
        select(
            work.status,
            func.count(),
            func.sum(work.attempt),
            func.sum(
                case(
                    (
                        schemas.c.pinned,
                        cast(schemas.c.complete, Float)
                        / func.nullif(schemas.c.total, 0),
                    ),
                    else_=0.0,
                )
            ),
        )
        .select_from(work)
        .join(schemas, true())
        .where(
            work.run_id == run_id,
            work.epoch == state.epoch,
        )
        .group_by(work.status)
    ).all()
    counts = {status: count for status, count, _, _ in rows}
    unique = state.dispatch.get("unique_observations", 0)
    versions = state.dispatch.get("observation_versions", 0)
    assert isinstance(unique, int) and isinstance(versions, int)
    root = db.scalar(
        select(StagedPopulation.status).where(
            StagedPopulation.run_id == run_id,
            StagedPopulation.epoch == state.epoch,
            StagedPopulation.operation == "catalogs",
        )
    )
    requests = state.dispatch.get("requests", 0)
    assert isinstance(requests, int)
    return CatalogDiscoveryProgress(
        catalogs_pinned=root == "complete",
        total=sum(counts.values()),
        queued=counts.get("queued", 0),
        running=counts.get("running", 0),
        complete=counts.get("complete", 0),
        partial_catalogs=round(sum(partial or 0 for _, _, _, partial in rows), 12),
        failed=counts.get("failed", 0),
        revoked=counts.get("revoked", 0),
        attempts=sum(attempts for _, _, attempts, _ in rows),
        unique_observations=unique,
        observation_versions=versions,
        replayed_observations=state.replays,
        requests=requests,
        phase=state.phase,
        readiness={
            kind: ReadinessVerificationProgress.model_validate(raw)
            for kind in ("applied", "missing")
            if isinstance(raw := state.comparison.get(kind + "_verification"), dict)
        },
        validation=(
            IdentityValidationProgress.model_validate(state.validation)
            if state.validation
            else None
        ),
    )


def read_progress(
    system_id: int, run_id: int, db: Session, user: User
) -> ScanProgressRead:
    # Observer SQL remains separately attributed; disconnecting a reader never changes worker ownership.
    with measure_scan(run_id, role="observer") as measurement:
        result = _read_progress(system_id, run_id, db, user)
        measurement.status = result.status
        return result
