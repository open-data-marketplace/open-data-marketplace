"""Durable background queue backed by queued Source system sync runs."""

import hashlib
import json
import logging
from collections.abc import Callable
from contextlib import ExitStack
from datetime import timedelta

from fastapi import HTTPException
from pydantic import JsonValue
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.assets.service import _utcnow
from app.audit.context import AuditContext, bind_audit_context
from app.audit.scan_activity import scan_activity, scan_session
from app.core.config import JobSettings, job_settings
from app.core.database.session import SessionLocal
from app.source_systems.model import (
    MANUAL_SOURCE_TYPE,
    SourceScanSubmission,
    SourceSystem,
    SourceSystemSyncRun,
    SourceSystemSyncTriggerType,
)
from app.source_systems.progress import record_activity
from app.source_systems.scan_logging import (
    emit_scan,
    new_scan_correlation_id,
    scan_log_context,
)
from app.source_systems.sync_service import run_source_system_sync
from app.source_systems.telemetry import measure_scan


def enqueue_source_sync(
    source: SourceSystem,
    db: Session,
    *,
    trigger_type: SourceSystemSyncTriggerType = "manual",
    requested_scope: dict[str, JsonValue] | None = None,
    job_kind: str = "sync",
    request_key: str | None = None,
    requested_by_id: int | None = None,
    coalescing_authority: dict[str, JsonValue] | None = None,
    submission_namespace: str | None = None,
    submission_intent: str | None = None,
) -> SourceSystemSyncRun:
    from app.connectors import create_default_registry

    # Manual sources have no connector that can supply scan observations.
    if source.source_type == MANUAL_SOURCE_TYPE:
        raise HTTPException(422, "Manual source systems do not support scanning")
    profile = create_default_registry().configuration(source.source_type)
    if (
        profile is not None
        and profile.flow == "configuration"
        and not (
            source.source_type == "soda"
            and job_kind == "quality"
            and trigger_type in {"manual", "api", "scheduled"}
        )
    ):
        raise HTTPException(
            422, "This source system supports connection configuration only"
        )
    # Enqueue and automatically pinned policies are operational scan activity, not manual configuration edits.
    with scan_activity(db):
        return _enqueue_source_sync(
            source,
            db,
            trigger_type=trigger_type,
            requested_scope=requested_scope,
            job_kind=job_kind,
            request_key=request_key,
            requested_by_id=requested_by_id,
            coalescing_authority=coalescing_authority,
            submission_namespace=submission_namespace,
            submission_intent=submission_intent,
        )


def _enqueue_source_sync(
    source: SourceSystem,
    db: Session,
    *,
    trigger_type: SourceSystemSyncTriggerType,
    requested_scope: dict[str, JsonValue] | None,
    job_kind: str,
    request_key: str | None,
    requested_by_id: int | None,
    coalescing_authority: dict[str, JsonValue] | None,
    submission_namespace: str | None,
    submission_intent: str | None,
) -> SourceSystemSyncRun:
    """Serialize all triggers on the parent; callers commit the durable queue row."""
    source = db.scalars(
        select(SourceSystem)
        .where(SourceSystem.id == source.id)
        .with_for_update(of=SourceSystem)
        .execution_options(populate_existing=True)
    ).one()
    from app.source_systems.request_coalescing import (
        digest,
        equivalence,
        normalize_scope,
        submission_feedback,
    )

    # A retry resolves its original logical submission, even after execution started or settings changed.
    original_scope = requested_scope
    requested_scope = normalize_scope(requested_scope, job_kind=job_kind)
    namespace = submission_namespace or f"source:{source.id}:user:{requested_by_id}"
    intent = submission_intent or digest(
        {
            "scope": requested_scope,
            "job_kind": job_kind,
            "trigger": trigger_type,
            "actor": requested_by_id,
        }
    )
    key_hash = digest(request_key) if request_key is not None else None
    if key_hash is not None:
        submitted = db.scalar(
            select(SourceScanSubmission).where(
                SourceScanSubmission.key_namespace == namespace,
                SourceScanSubmission.key_sha256 == key_hash,
            )
        )
        if submitted is not None:
            if (
                submitted.request_digest != intent
                or submitted.source_system_id != source.id
            ):
                raise HTTPException(
                    409, "Idempotency key was used for a different scan request"
                )
            if submitted.run_id is None:
                raise HTTPException(409, "Original scan history is no longer available")
            existing = db.get_one(SourceSystemSyncRun, submitted.run_id)
            submission_feedback(existing, submitted, "replayed")
            return existing
    # Historical keys retain their original pre-coalescing intent contract and are never silently reassigned.
    legacy_intent = hashlib.sha256(
        json.dumps(
            {
                "scope": original_scope,
                "job_kind": job_kind,
                "trigger": trigger_type,
                "actor": requested_by_id,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    if request_key is not None:
        existing = db.scalar(
            select(SourceSystemSyncRun).where(
                SourceSystemSyncRun.source_system_id == source.id,
                SourceSystemSyncRun.request_key == request_key,
            )
        )
        if existing is not None:
            if existing.request_digest != legacy_intent:
                raise HTTPException(
                    409, "Idempotency key was used for a different scan request"
                )
            return existing
    predecessor = db.scalar(
        select(SourceSystemSyncRun.id)
        .where(
            SourceSystemSyncRun.source_system_id == source.id,
            SourceSystemSyncRun.status.in_(("queued", "running")),
        )
        .order_by(SourceSystemSyncRun.id)
        .limit(1)
    )
    # Pin the immutable snapshot at enqueue time, before another draft can publish.
    from app.source_systems.scan_model import ScanPolicy

    if job_kind != "quality" and source.active_scan_policy_id is None:
        baseline = ScanPolicy(
            source_system_id=source.id,
            version=(
                db.scalar(
                    select(func.max(ScanPolicy.version)).where(
                        ScanPolicy.source_system_id == source.id
                    )
                )
                or 0
            )
            + 1,
            status="published",
            published_at=_utcnow(),
        )
        db.add(baseline)
        db.flush()
        source.active_scan_policy_id = baseline.id
    from app.source_systems.filter_group_service import snapshot

    # Persist identity with the queue row so subsequent processes can resolve it after commit.
    run = SourceSystemSyncRun(
        log_correlation_id=new_scan_correlation_id(),
        lineage_snapshot={
            **(source.lineage_configuration or {}),
            "import_lineage": bool(source.import_lineage),
        }
        if job_kind != "quality"
        else None,
        mapping_snapshot=snapshot(db, source, lock=True).model_dump(mode="json")
        if job_kind != "quality"
        else None,
        source_system_id=source.id,
        trigger_type=trigger_type,
        request_key=request_key,
        request_digest=legacy_intent,
        requested_by_id=requested_by_id,
        scope_json=requested_scope,
        job_kind=job_kind,
        scan_policy_id=source.active_scan_policy_id if job_kind != "quality" else None,
    )
    from app.source_systems.scan_performance import pin_configuration

    pin_configuration(db, run)
    # Only known authority contexts can share execution; no running or previously started parent qualifies.
    authority: dict[str, JsonValue] | None = coalescing_authority
    if authority is None and requested_by_id is not None:
        authority = {"kind": "human", "user_id": requested_by_id}
    if authority is None and trigger_type == "scheduled":
        authority = {"kind": "scheduled"}
    run.coalescing_digest = equivalence(db, source, run, authority)
    existing = None
    if run.coalescing_digest is not None:
        existing = db.scalar(
            select(SourceSystemSyncRun)
            .where(
                SourceSystemSyncRun.source_system_id == source.id,
                SourceSystemSyncRun.status == "queued",
                SourceSystemSyncRun.started_at.is_(None),
                SourceSystemSyncRun.coalescing_digest == run.coalescing_digest,
            )
            .order_by(SourceSystemSyncRun.id)
            .limit(1)
            .with_for_update(of=SourceSystemSyncRun)
            .execution_options(populate_existing=True)
        )
    coalesced = existing is not None
    if existing is not None:
        run = existing
    else:
        db.add(run)
        record_activity(
            run,
            "queued",
            f"Queued — waiting for Source scan {predecessor} to finish."
            if predecessor
            else "Queued — waiting for worker.",
        )
        db.flush()
    from app.source_systems.scan_history import ensure_scan_operation

    ensure_scan_operation(db, run)
    # Each deliberate submission retains its origin, caller and timestamp; key retries add nothing.
    submission = SourceScanSubmission(
        source_system_id=source.id,
        run_id=run.id,
        origin=trigger_type,
        requested_by_id=requested_by_id,
        application_id=authority.get("application_id") if authority else None,
        credential_id=authority.get("credential_id") if authority else None,
        key_namespace=namespace,
        key_sha256=key_hash,
        request_digest=intent,
        equivalence_digest=run.coalescing_digest or digest([intent, namespace]),
        requested_scope=original_scope,
        coalesced=coalesced,
    )
    db.add(submission)
    db.flush()
    submission_feedback(run, submission, "coalesced" if coalesced else "created")
    return run


def _fail_stale_syncs(
    settings: JobSettings, *, session_factory: Callable[[], Session] | None = None
) -> int:
    from app.source_systems.execution_lease import database_now

    factory = session_factory or SessionLocal
    with factory() as db:
        now = database_now(db)
        cutoff = now - timedelta(seconds=settings.stale_run_seconds)
        candidates = list(
            db.execute(
                select(SourceSystemSyncRun.id, SourceSystemSyncRun.source_system_id)
                .where(
                    SourceSystemSyncRun.status == "running",
                    or_(
                        SourceSystemSyncRun.lease_expires_at <= now,
                        SourceSystemSyncRun.lease_expires_at.is_(None)
                        & (
                            func.coalesce(
                                SourceSystemSyncRun.heartbeat_at,
                                SourceSystemSyncRun.started_at,
                                SourceSystemSyncRun.created_at,
                            )
                            < cutoff
                        ),
                    ),
                )
                .order_by(SourceSystemSyncRun.id)
                .limit(100)
            )
        )
    from app.source_systems.scan_history import recover_listings

    with scan_session(factory) as db:
        recovered = recover_listings(db, settings.stale_run_seconds)
    for run_id, source_id in candidates:
        with ExitStack() as logs, scan_session(factory) as db, db.begin():
            # Recovery of abandoned runs is performed by the background worker, not a person.
            bind_audit_context(db, AuditContext.for_system("background-worker"))
            if (
                db.scalar(
                    select(SourceSystem.id)
                    .where(
                        SourceSystem.id == source_id,
                    )
                    .with_for_update(skip_locked=True)
                )
                is None
            ):
                continue
            run = db.scalar(
                select(SourceSystemSyncRun)
                .where(
                    SourceSystemSyncRun.id == run_id,
                )
                .with_for_update(skip_locked=True)
            )
            if run is None or run.status != "running":
                continue
            heartbeat = run.heartbeat_at or run.started_at or run.created_at
            current_time = database_now(db)
            if (
                run.lease_expires_at is not None and run.lease_expires_at > current_time
            ) or (run.lease_expires_at is None and heartbeat >= cutoff):
                continue
            # Recovery may run in another scan's heartbeat. Restore that identity after this transaction.
            correlation_id, generation = (
                run.log_correlation_id,
                run.execution_generation,
            )
            logs.enter_context(
                scan_log_context(
                    run.id,
                    source_id,
                    run.log_correlation_id,
                    "recovery",
                    generation=run.execution_generation,
                )
            )
            source = db.get_one(SourceSystem, source_id)
            source.execution_generation += 1
            run.lease_token = None
            if (run.scope_json or {}).get("unity_discovery_mode") == "staged":
                # A new ownership generation resumes durable discovery/application checkpoints on the same run.
                from app.source_systems.scan_history import (
                    add_diagnostic,
                    ensure_scan_operation,
                )

                add_diagnostic(
                    db,
                    ensure_scan_operation(db, run),
                    "execution",
                    "warning",
                    "stale_worker",
                )
                run.status = "queued"
                run.error_code = run.error_message = None
                run.completed_at = None
                record_activity(
                    run,
                    "queued",
                    "Worker lease expired; durable Unity work queued for recovery.",
                    level="warning",
                )
                outcome = "queued"
            else:
                run.status = "failed"
                run.inventory_complete = False
                record_activity(
                    run,
                    "failed",
                    "Worker lease expired. Committed quality evidence is preserved; start a new scan to retry."
                    if run.job_kind == "quality"
                    else "Worker lease expired. Committed metadata is preserved; this run did not reconcile unseen Assets.",
                    level="error",
                )
                run.error_code = "stale_worker"
                run.error_message = (
                    "Worker heartbeat expired; enqueue a new run to retry"
                )
                run.completed_at = now
                from app.source_systems.scan_history import record_failure

                record_failure(db, run, "stale_worker")
                # A stale application request retains a terminal metadata assessment alongside its failed run.
                from app.external_applications.scan_service import finish_receipt

                finish_receipt(db, run)
                outcome = "failed"
            recovered += 1
        # The recovery transaction has committed; bind the peer again for the detached receipt.
        with scan_log_context(
            run_id, source_id, correlation_id, "recovery", generation=generation
        ):
            emit_scan(
                "scan.interrupted",
                logging.WARNING,
                status=outcome,
                reason_code="stale_worker",
            )
            if outcome == "failed":
                emit_scan(
                    "scan.failed",
                    logging.ERROR,
                    status="failed",
                    reason_code="stale_worker",
                )
    return recovered


def earlier_source_request():
    # A parked staged parent remains ahead of later requests while its catalog children are running.
    earlier = aliased(SourceSystemSyncRun)
    return (
        select(earlier.id)
        .where(
            earlier.source_system_id == SourceSystemSyncRun.source_system_id,
            earlier.id < SourceSystemSyncRun.id,
            earlier.status.in_(("queued", "running")),
        )
        .exists()
    )


def _process_next_sync(
    *,
    settings: JobSettings | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> bool:
    """Process one eligible durable job; competing workers claim in the orchestrator."""
    resolved_settings = settings or job_settings()
    from app.unity_catalog.sync.concurrency import blocked_parent, process_catalog

    if process_catalog(SessionLocal, resolved_settings, should_stop or (lambda: False)):
        return True
    fail_stale_syncs(resolved_settings)
    if should_stop is not None and should_stop():
        return False
    with SessionLocal() as db:
        running = select(SourceSystemSyncRun.source_system_id).where(
            SourceSystemSyncRun.status == "running"
        )
        run_id = db.scalar(
            select(SourceSystemSyncRun.id)
            .where(
                SourceSystemSyncRun.status == "queued",
                SourceSystemSyncRun.source_system_id.not_in(running),
                ~blocked_parent(),
                ~earlier_source_request(),
            )
            # Staged Unity coordinators rejoin the ready queue after each bounded handoff; other connectors keep FIFO submission order.
            .order_by(
                case(
                    (
                        SourceSystemSyncRun.performance_settings["mode"].as_string()
                        == "staged",
                        SourceSystemSyncRun.updated_at,
                    ),
                    else_=SourceSystemSyncRun.created_at,
                ),
                SourceSystemSyncRun.id,
            )
            .limit(1)
        )
    if run_id is None:
        return False
    try:
        if settings is None and should_stop is None:
            run_source_system_sync(run_id)
        else:
            run_source_system_sync(
                run_id, settings=resolved_settings, should_stop=should_stop
            )
    except HTTPException as error:
        if error.status_code not in {404, 409}:
            emit_scan(
                "scan.claim_error",
                logging.ERROR,
                scan_job_id=run_id,
                error=error,
                error_type=type(error).__name__,
            )
            raise RuntimeError("Sync worker could not claim a queued run") from None
        # Another worker claimed the job, or source deletion removed it after this poll selected it.
        return False
    return True


def process_next_sync(
    *,
    settings: JobSettings | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> bool:
    # Queue selection/recovery traffic is separate from the nested scanner measurement and idle polling stays visible.
    with measure_scan(0, role="queue") as measurement:
        result = _process_next_sync(settings=settings, should_stop=should_stop)
        measurement.status = "processed" if result else "idle"
        return result


def fail_stale_syncs(
    settings: JobSettings, *, session_factory: Callable[[], Session] | None = None
) -> int:
    # Recovery probes from idle workers, schedulers and heartbeat threads have their own attribution.
    with measure_scan(0, role="maintenance") as measurement:
        result = _fail_stale_syncs(settings, session_factory=session_factory)
        measurement.status = "recovery_probe"
        return result
