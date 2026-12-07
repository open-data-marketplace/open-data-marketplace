"""Persist operational evidence alongside existing scan outcomes and independent listings."""

from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from time import monotonic

from pydantic import JsonValue
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.connectors.models import DiscoveredAsset, DiscoveryBatch
from app.source_systems.execution_lease import database_now
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
)
from app.source_systems.scan_diagnostics import (
    VISIBILITY_LIMITS,
    Severity,
    Stage,
    exception_code,
    failure_message,
    safe_code,
)
from app.source_systems.scan_history_model import ScanDiagnostic, ScanOperation
from app.source_systems.scan_logging import new_scan_correlation_id
from app.source_systems.scan_performance import artifact_digest, digest, revision
from app.source_systems.telemetry import ScanTelemetry, current_scan


@contextmanager
def listing_measurement() -> Iterator[None]:
    # Reuse bounded HTTP counters without inventing a sync-run ID or emitting a worker performance receipt.
    token = current_scan.set(ScanTelemetry(0, role="catalog_listing"))
    try:
        yield
    finally:
        current_scan.reset(token)


def listing_metrics(*, complete: bool) -> dict[str, JsonValue]:
    # Only aggregate requests/retries survive; interrupted listings retain explicitly partial measurements.
    measurement = current_scan.get()
    if measurement is None or measurement.role != "catalog_listing":
        return {}
    return {
        "provider_requests": sum(row.requests for row in measurement.requests.values()),
        "provider_retries": sum(row.retries for row in measurement.requests.values()),
        "provider_metrics_complete": complete,
    }


def operation_context(
    db: Session, source: SourceSystem
) -> tuple[str, str | None, dict[str, JsonValue]]:
    # Store revisions and safe execution settings, never endpoint URLs, usernames, passwords or tokens.
    connection = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source.id
        )
    )
    configuration = None
    if connection is not None:
        configuration = digest(
            [
                connection.connector_type,
                connection.host,
                connection.port,
                connection.database_name,
                connection.ssl_mode,
                connection.connection_options_json,
                connection.credential_version,
                connection.username,
            ]
        )
    return (
        connection.connector_type if connection else source.source_type,
        configuration,
        {
            "source_type": source.source_type,
            "application_code_digest": artifact_digest(),
            "credential_revision": connection.credential_version
            if connection
            else None,
        },
    )


def ensure_scan_operation(db: Session, run: SourceSystemSyncRun) -> ScanOperation:
    # Each execution has one receipt even after lease takeover or several coalesced submissions.
    existing = (
        db.scalar(select(ScanOperation).where(ScanOperation.run_id == run.id))
        if run.id
        else None
    )
    if existing is not None:
        return existing
    if run.id is None:
        db.flush()
    if run.log_correlation_id is None:
        run.log_correlation_id = new_scan_correlation_id()
    source = db.get_one(SourceSystem, run.source_system_id)
    connector, configuration, context = operation_context(db, source)
    from app.source_systems.model import SourceSystemSyncSchedule
    from app.source_systems.scan_model import ScanPolicy

    policy = db.get(ScanPolicy, run.scan_policy_id) if run.scan_policy_id else None
    schedule = (
        db.scalar(
            select(SourceSystemSyncSchedule).where(
                SourceSystemSyncSchedule.source_system_id == source.id
            )
        )
        if run.trigger_type == "scheduled"
        else None
    )
    operation = ScanOperation(
        source_system_id=source.id,
        run_id=run.id,
        operation="quality_scan"
        if run.job_kind == "quality"
        else "catalog_listing"
        if run.job_kind == "discovery"
        else "lineage_extraction"
        if run.job_kind == "lineage"
        else "metadata_scan",
        origin=run.trigger_type,
        requested_by_id=run.requested_by_id,
        correlation_id=run.log_correlation_id or new_scan_correlation_id(),
        connector_type="databricks_sql_warehouse"
        if run.job_kind == "sql_enrichment"
        else connector,
        configuration_revision=configuration,
        application_revision=revision(),
        context={
            **context,
            "policy_version": policy.version if policy else None,
            "schedule_id": schedule.id if schedule else None,
            "schedule": {
                "interval_minutes": schedule.interval_minutes,
                "cron_expression": schedule.cron_expression,
                "timezone": schedule.timezone,
            }
            if schedule
            else None,
            "requested_scope": run.scope_json,
            "mapping_revision": digest(run.mapping_snapshot),
            "lineage_revision": digest(run.lineage_snapshot),
            "performance_settings": run.performance_settings,
        },
        status="queued",
        created_at=run.created_at,
    )
    db.add(operation)
    db.flush()
    return operation


def add_diagnostic(
    db: Session,
    operation: ScanOperation,
    stage: Stage,
    severity: Severity,
    code: str,
    count: int = 1,
) -> None:
    # Upsert whole counters in the same transaction as their scan checkpoint; rollback/replay cannot inflate them.
    if count <= 0:
        return
    code = safe_code(code)
    statement = insert(ScanDiagnostic).values(
        operation_id=operation.id,
        stage=stage,
        severity=severity,
        code=code,
        occurrences=count,
    )
    db.execute(
        statement.on_conflict_do_update(
            constraint="uq_scan_diagnostic_group",
            set_={
                "occurrences": ScanDiagnostic.occurrences + count,
                "updated_at": func.timezone("UTC", func.clock_timestamp()),
            },
        )
    )


def record_batch_diagnostics(
    db: Session, run: SourceSystemSyncRun, batch: DiscoveryBatch
) -> None:
    # Enumeration categories are more precise than their accompanying generic warning; count each signal once.
    grouped: Counter[tuple[Stage, str]] = Counter()
    for item in batch.enumerations:
        if (
            item.diagnostic
            and item.status
            not in {
                "complete",
                "excluded",
                "not_requested",
            }
            and not (item.status == "limited" and item.diagnostic in VISIBILITY_LIMITS)
        ):
            stage: Stage = (
                "list_catalogs" if item.container_identity is None else "read_metadata"
            )
            grouped[(stage, safe_code(item.diagnostic))] += 1
    enumeration_codes = {code for _, code in grouped}
    for warning in batch.warnings:
        code = safe_code(warning)
        if grouped and (
            code in enumeration_codes or warning == "Container enumeration incomplete"
        ):
            continue
        grouped[("read_metadata", code)] += 1
    if grouped:
        operation = ensure_scan_operation(db, run)
        for (stage, code), count in grouped.items():
            add_diagnostic(db, operation, stage, "warning", code, count)


def record_failure(
    db: Session, run: SourceSystemSyncRun, code: str, stage: Stage = "execution"
) -> None:
    # Main failure causes remain available independently of bounded activity logs and private object evidence.
    operation = ensure_scan_operation(db, run)
    add_diagnostic(db, operation, stage, "error", code)


def begin_listing(
    db: Session,
    source: SourceSystem,
    actor_id: int,
    purpose: str,
    origin: str = "manual",
) -> ScanOperation:
    # Commit before remote I/O so failures, request interruption and process restarts leave a durable receipt.
    connector, configuration, context = operation_context(db, source)
    operation = ScanOperation(
        source_system_id=source.id,
        operation="catalog_listing",
        origin=origin,
        requested_by_id=actor_id,
        correlation_id=new_scan_correlation_id(),
        connector_type=connector,
        configuration_revision=configuration,
        application_revision=revision(),
        context={
            **context,
            "purpose": purpose,
            "requested_scope": {"catalogs_only": True},
        },
        status="running",
        started_at=database_now(db),
    )
    db.add(operation)
    db.commit()
    return operation


def finish_listing(
    db: Session,
    operation_id: int,
    *,
    count: int | None = None,
    error: Exception | None = None,
    code: str | None = None,
    run_id: int | None = None,
) -> ScanOperation:
    # A recovered request cannot later publish a successful result over its durable interrupted outcome.
    operation = db.scalar(
        select(ScanOperation)
        .where(ScanOperation.id == operation_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if operation is None or operation.status != "running":
        from fastapi import HTTPException

        raise HTTPException(409, failure_message("request_interrupted"))
    failure = (
        exception_code(error)
        if error is not None
        else safe_code(code)
        if code
        else None
    )
    operation.context = {**operation.context, **listing_metrics(complete=True)}
    operation.status = "failed" if failure else "succeeded"
    operation.error_code = failure
    operation.completed_at = database_now(db)
    operation.inventory_complete = failure is None
    operation.catalogs_discovered = count
    operation.run_id = run_id
    if failure:
        add_diagnostic(db, operation, "list_catalogs", "error", failure)
    db.commit()
    return operation


def recover_listings(db: Session, stale_seconds: int) -> int:
    # Standalone listing recovery never takes scan ownership or changes the Source execution generation.
    cutoff = database_now(db) - timedelta(seconds=stale_seconds)
    operations = list(
        db.scalars(
            select(ScanOperation)
            .where(
                ScanOperation.run_id.is_(None),
                ScanOperation.status == "running",
                ScanOperation.updated_at < cutoff,
            )
            .with_for_update(skip_locked=True)
            .limit(100)
        )
    )
    for operation in operations:
        operation.status, operation.error_code = "failed", "request_interrupted"
        operation.inventory_complete = False
        operation.completed_at = database_now(db)
        add_diagnostic(db, operation, "execution", "error", "request_interrupted")
    db.commit()
    return len(operations)


def read_listing(
    db: Session, operation_id: int, catalogs: Iterator[DiscoveredAsset]
) -> list[DiscoveredAsset]:
    # Long multi-page listings refresh liveness without storing individual names or keeping a transaction across requests.
    from fastapi import HTTPException

    from app.core.config import job_settings

    interval = min(10, job_settings().stale_run_seconds / 3)
    heartbeat = monotonic()
    result: list[DiscoveredAsset] = []
    for catalog in catalogs:
        result.append(catalog)
        if monotonic() - heartbeat >= interval:
            operation = db.scalar(
                select(ScanOperation)
                .where(ScanOperation.id == operation_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if operation is None or operation.status != "running":
                raise HTTPException(409, failure_message("request_interrupted"))
            operation.context = {**operation.context, **listing_metrics(complete=False)}
            operation.updated_at = database_now(db)
            db.commit()
            heartbeat = monotonic()
    return result
