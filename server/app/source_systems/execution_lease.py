"""Database-fenced scan ownership; remote I/O never holds a repository transaction."""

import logging
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from threading import Event, Thread
from time import monotonic, sleep
from typing import cast

from pydantic import JsonValue
from sqlalchemy import event, exists, func, or_, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, SessionTransaction, defer

from app.core.database.errors import RETRYABLE_TRANSACTION_STATES, sqlstate
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.source_systems.scan_logging import ScanWorkerRole, emit_scan, scan_log_context
from app.source_systems.telemetry import (
    coordinated,
    coordination,
    coordination_metric,
    measure_scan,
    phase,
)


class DiscoveryDeferred(Exception):
    """The coordinator yielded capacity to durable catalog work."""


class RenewalDeferred(Exception):
    """An authoritative application transaction currently holds the ownership lock."""


class LeaseLost(Exception):
    code = "execution_lease_lost"
    message = "Scan ownership expired or was replaced; no further writes are permitted"


class ScanCancelled(Exception):
    code = "worker_shutdown"
    message = "Worker stopped at a safe transaction boundary"


class FilterConfigurationChanged(Exception):
    code = "filter_configuration_changed"
    message = (
        "Filter Groups changed during this scan. The current transaction was rolled "
        "back; start a new scan to use the saved filters."
    )


def pinned_filter_group_revisions(
    snapshot: dict[str, JsonValue] | None,
) -> tuple[tuple[int, int], ...]:
    # Older snapshots without groups cannot authorize filters added after the scan was submitted.
    from app.source_systems.filter_group_schemas import DelegationSnapshot

    if snapshot is None:
        return ()
    return tuple(
        (group.group_id, group.revision)
        for group in DelegationSnapshot.model_validate(snapshot).groups
    )


@dataclass
class RenewalSchedule:
    # Scheduling is process-local; successful committed renewal is still conditional on database ownership.
    last_renewed: float = field(default_factory=monotonic)
    lost: Event = field(default_factory=Event)
    closed: Event = field(default_factory=Event)


@dataclass(frozen=True)
class RunLease:
    # A source generation and unguessable claim token distinguish every process ownership attempt.
    run_id: int
    source_id: int
    generation: int
    token: str
    seconds: int
    should_stop: Callable[[], bool]
    child_id: int | None = None
    child_attempt: int = 0
    staged: bool = False
    scheduling_wait_seconds: float | None = None
    schedule: RenewalSchedule = field(
        default_factory=RenewalSchedule, compare=False, repr=False
    )

    log_correlation_id: str | None = field(default=None, repr=False, compare=False)
    resumed: bool = False
    filter_group_revisions: tuple[tuple[int, int], ...] | None = None

    def stop_provider_read(self) -> bool:
        # Tell connectors immediately when the heartbeat learns that a source revoked this worker.
        if self.schedule.lost.is_set():
            raise LeaseLost()
        return self.should_stop()

    def log_context(self, role: ScanWorkerRole):
        # Detach only the public operational scalars for execution and heartbeat logs.
        return scan_log_context(
            self.run_id,
            self.source_id,
            self.log_correlation_id,
            role,
            child_id=self.child_id,
            generation=self.generation,
        )


def database_now(db: Session) -> datetime:
    # Database time, not independent worker clocks, determines lease expiry.
    value = db.scalar(select(func.timezone("UTC", func.clock_timestamp())))
    assert isinstance(value, datetime)
    return value


@coordinated("fence")
def require_lease(
    db: Session,
    lease: RunLease,
    *,
    terminal: bool = False,
    check_stop: bool = True,
    defer_locked: bool = False,
) -> None:
    # Cached cadence never authorizes a write; every boundary locks Source, Run, then child before reading database time.
    if lease.staged and lease.schedule.lost.is_set():
        raise LeaseLost()
    with db.no_autoflush:
        with phase("ownership_lock"):
            source = db.execute(
                select(
                    SourceSystem.execution_generation,
                    SourceSystem.is_active,
                    SourceSystem.is_deleting,
                )
                .where(SourceSystem.id == lease.source_id)
                .with_for_update(skip_locked=defer_locked)
            ).one_or_none()
            if (
                defer_locked
                and source is None
                and db.scalar(
                    select(exists().where(SourceSystem.id == lease.source_id))
                )
            ):
                raise RenewalDeferred()
            row = db.execute(
                select(
                    SourceSystemSyncRun.status,
                    SourceSystemSyncRun.execution_generation,
                    SourceSystemSyncRun.lease_token,
                    SourceSystemSyncRun.lease_expires_at,
                )
                .where(
                    SourceSystemSyncRun.id == lease.run_id,
                    SourceSystemSyncRun.source_system_id == lease.source_id,
                )
                .with_for_update(skip_locked=defer_locked)
            ).one_or_none()
            if (
                defer_locked
                and row is None
                and db.scalar(
                    select(exists().where(SourceSystemSyncRun.id == lease.run_id))
                )
            ):
                raise RenewalDeferred()
            if (
                source is None
                or row is None
                or source.execution_generation != lease.generation
                or row.execution_generation != lease.generation
            ):
                raise LeaseLost()
            if lease.staged and check_stop and not source.is_active:
                from app.source_systems.sync_service import SyncFailure

                raise SyncFailure("inactive_source", "Source system is not active")
            if lease.staged and check_stop and source.is_deleting:
                raise LeaseLost()
            if lease.child_id is None:
                now = database_now(db)
                if (
                    row.lease_token != lease.token
                    or row.lease_expires_at is None
                    or row.lease_expires_at <= now
                    or (row.status != "running" and not terminal)
                ):
                    raise LeaseLost()
                valid_until = row.lease_expires_at
            else:
                from app.unity_catalog.sync.staging_model import (
                    StagedCatalogWork,
                    StagedDiscovery,
                )

                child = db.execute(
                    select(
                        StagedCatalogWork.run_id,
                        StagedCatalogWork.epoch,
                        StagedCatalogWork.status,
                        StagedCatalogWork.token,
                        StagedCatalogWork.attempt,
                        StagedCatalogWork.lease_expires_at,
                        StagedDiscovery.epoch.label("accepted_epoch"),
                        StagedDiscovery.phase,
                    )
                    .join(
                        StagedDiscovery,
                        StagedDiscovery.run_id == StagedCatalogWork.run_id,
                    )
                    .where(StagedCatalogWork.id == lease.child_id)
                    .with_for_update(of=StagedCatalogWork, skip_locked=defer_locked)
                ).one_or_none()
                if (
                    defer_locked
                    and child is None
                    and db.scalar(
                        select(exists().where(StagedCatalogWork.id == lease.child_id))
                    )
                ):
                    raise RenewalDeferred()
                now = database_now(db)
                if (
                    row.status != "queued"
                    or child is None
                    or child.phase != "discovery"
                    or child.run_id != lease.run_id
                    or child.epoch != child.accepted_epoch
                    or child.status != "running"
                    or child.token != lease.token
                    or child.attempt != lease.child_attempt
                    or child.lease_expires_at is None
                    or child.lease_expires_at <= now
                ):
                    raise LeaseLost()
                valid_until = child.lease_expires_at
                db.info["scan_lease_epoch"] = child.epoch
            db.info["scan_database_now"] = now
            db.info["scan_valid_until"] = valid_until
        if check_stop and lease.should_stop():
            raise ScanCancelled()
        if check_stop:
            from app.external_applications.scan_service import authorize_execution

            authorize_execution(db, lease.run_id)
            if lease.filter_group_revisions is not None:
                from app.source_systems.filter_group_model import FilterGroup

                # Short shared locks order filter saves around each commit, never around remote discovery.
                revisions = tuple(
                    (identifier, revision)
                    for identifier, revision in db.execute(
                        select(FilterGroup.id, FilterGroup.revision)
                        .where(
                            FilterGroup.source_system_id == lease.source_id,
                            FilterGroup.deleted_at.is_(None),
                        )
                        .order_by(FilterGroup.id)
                        .with_for_update(read=True)
                    )
                )
                if revisions != lease.filter_group_revisions:
                    raise FilterConfigurationChanged()


def fenced_run(
    db: Session,
    lease: RunLease,
    *,
    terminal: bool = False,
    allow_stopped: bool = False,
    load_payload: bool = False,
    defer_locked: bool = False,
) -> SourceSystemSyncRun:
    # Every metadata, lineage and terminal write uses the same ownership check and source-first lock order.
    require_lease(
        db,
        lease,
        terminal=terminal,
        check_stop=not allow_stopped,
        defer_locked=defer_locked,
    )
    db.info["scan_allow_stopped"] = allow_stopped
    db.info["scan_lease"] = lease
    db.info["scan_terminal"] = terminal
    if lease.staged and not load_payload:
        # Control transactions omit large scope, immutable snapshots and bounded activity unless a caller actually needs them.
        return db.scalars(
            select(SourceSystemSyncRun)
            .where(SourceSystemSyncRun.id == lease.run_id)
            .options(
                defer(SourceSystemSyncRun.scope_json),
                defer(SourceSystemSyncRun.mapping_snapshot),
                defer(SourceSystemSyncRun.lineage_snapshot),
                defer(SourceSystemSyncRun.progress_json),
            )
        ).one()
    return db.get_one(SourceSystemSyncRun, lease.run_id)


@event.listens_for(Session, "before_commit")
@coordinated("commit_fence")
def fence_commit(db: Session) -> None:
    # Ownership may expire during a transaction; failed validation rolls back the whole uncommitted unit.
    transfer = db.info.get("scan_transfer")
    if transfer is not None:
        _fence_transfer(db)
        return
    lease = db.info.get("scan_lease")
    if isinstance(lease, RunLease):
        # Flush within the reversible transaction before current authorization reads refresh observed rows.
        db.flush()
        terminal = bool(db.info.get("scan_terminal"))
        require_lease(
            db,
            lease,
            terminal=terminal,
            check_stop=not bool(db.info.get("scan_allow_stopped")),
        )
        if not terminal and lease.staged:
            renew_if_due(db, lease)
        elif not terminal:
            coordination_metric("commit_renewal_scheduled")
            now = database_now(db)
            if lease.child_id is None:
                run = db.get_one(SourceSystemSyncRun, lease.run_id)
                run.heartbeat_at = now
                run.lease_expires_at = now + timedelta(seconds=lease.seconds)
            else:
                from app.unity_catalog.sync.staging_model import StagedCatalogWork

                child = db.get_one(StagedCatalogWork, lease.child_id)
                child.heartbeat_at = now
                child.lease_expires_at = now + timedelta(seconds=lease.seconds)


def heartbeat_interval(lease: RunLease) -> float:
    # At least two thirds of the lease remains for contention, a failed renewal and bounded recovery.
    from app.core.config import unity_staging_settings

    return min(unity_staging_settings().heartbeat_seconds, lease.seconds / 3)


def renewal_due(lease: RunLease) -> bool:
    # Monotonic scheduling cannot extend database validity or be affected by wall-clock corrections.
    return monotonic() - lease.schedule.last_renewed >= heartbeat_interval(lease)


def renew_if_due(db: Session, lease: RunLease) -> None:
    # Both foreground and background use one database-time gate; concurrent due callers cannot renew twice.
    if (
        lease.schedule.closed.is_set()
        or not renewal_due(lease)
        or db.info.get("unity_renewal") is not None
    ):
        return
    from app.unity_catalog.sync.staging_model import StagedCatalogWork, StagedDiscovery

    with coordination("renewal"):
        issued = monotonic()
        now = database_now(db)
        source_valid = exists().where(
            SourceSystem.id == lease.source_id,
            SourceSystem.execution_generation == lease.generation,
            SourceSystem.is_active.is_(True),
            SourceSystem.is_deleting.is_(False),
        )
        if lease.child_id is None:
            statement = (
                update(SourceSystemSyncRun)
                .where(
                    SourceSystemSyncRun.id == lease.run_id,
                    SourceSystemSyncRun.source_system_id == lease.source_id,
                    SourceSystemSyncRun.execution_generation == lease.generation,
                    SourceSystemSyncRun.lease_token.collate("C") == lease.token,
                    SourceSystemSyncRun.status == "running",
                    SourceSystemSyncRun.lease_expires_at > now,
                    source_valid,
                    or_(
                        SourceSystemSyncRun.heartbeat_at.is_(None),
                        SourceSystemSyncRun.heartbeat_at
                        <= now - timedelta(seconds=heartbeat_interval(lease)),
                    ),
                )
                .values(
                    heartbeat_at=now,
                    lease_expires_at=now + timedelta(seconds=lease.seconds),
                )
            )
        else:
            parent_valid = exists().where(
                SourceSystemSyncRun.id == lease.run_id,
                SourceSystemSyncRun.source_system_id == lease.source_id,
                SourceSystemSyncRun.execution_generation == lease.generation,
                SourceSystemSyncRun.status == "queued",
            )
            epoch_valid = exists().where(
                StagedDiscovery.run_id == lease.run_id,
                StagedDiscovery.phase == "discovery",
                StagedDiscovery.epoch == StagedCatalogWork.epoch,
            )
            statement = (
                update(StagedCatalogWork)
                .where(
                    StagedCatalogWork.id == lease.child_id,
                    StagedCatalogWork.run_id == lease.run_id,
                    StagedCatalogWork.source_id == lease.source_id,
                    StagedCatalogWork.token.collate("C") == lease.token,
                    StagedCatalogWork.attempt == lease.child_attempt,
                    StagedCatalogWork.status == "running",
                    StagedCatalogWork.lease_expires_at > now,
                    source_valid,
                    parent_valid,
                    epoch_valid,
                    or_(
                        StagedCatalogWork.heartbeat_at.is_(None),
                        StagedCatalogWork.heartbeat_at
                        <= now - timedelta(seconds=heartbeat_interval(lease)),
                    ),
                )
                .values(
                    heartbeat_at=now,
                    lease_expires_at=now + timedelta(seconds=lease.seconds),
                )
            )
        result = cast(
            CursorResult,
            db.execute(statement.execution_options(synchronize_session=False)),
        )
        if result.rowcount == 1:
            coordination_metric("renewal_rows_updated")
            db.info["scan_valid_until"] = now + timedelta(seconds=lease.seconds)
        else:
            # A racing successful renewal is harmless; expiry/revocation still fails closed on a current locked read.
            try:
                require_lease(db, lease)
            except LeaseLost:
                coordination_metric("renewal_rejected")
                raise
            coordination_metric("heartbeat_recent_skips")
        db.info["unity_renewal"] = (
            lease,
            issued,
            result.rowcount == 1,
            db.get_nested_transaction() or db.get_transaction(),
        )


@event.listens_for(Session, "after_commit")
def renewal_committed(db: Session) -> None:
    # Releasing a SAVEPOINT does not acknowledge the outer renewal transaction.
    if db.in_nested_transaction():
        return
    pending = db.info.pop("unity_renewal", None)
    if pending is not None:
        lease, issued, updated, _transaction = pending
        lease.schedule.last_renewed = max(lease.schedule.last_renewed, issued)
        if updated:
            coordination_metric("heartbeat_renewals")


@event.listens_for(Session, "after_soft_rollback")
def renewal_rolled_back(db: Session, previous: SessionTransaction) -> None:
    # Only a rollback containing the conditional write discards its pending acknowledgement.
    pending = db.info.get("unity_renewal")
    if pending is not None and (previous.parent is None or pending[3] is previous):
        db.info.pop("unity_renewal", None)


def transfer_lease(
    db: Session, lease: RunLease, kind: str, *, allow_stopped: bool = False
) -> None:
    # Intentional token revocation has its own commit fence rather than disabling ownership protection.
    if kind not in {"park", "child", "failure", "epoch"}:
        raise ValueError("Unknown lease transfer")
    db.info["scan_transfer"] = (
        lease,
        kind,
        db.info["scan_valid_until"],
        db.info.get("scan_lease_epoch"),
        allow_stopped,
    )
    db.info.pop("scan_lease", None)


def _fence_transfer(db: Session) -> None:
    # The initial source lock stays held through this boundary; live authority and pre-transfer expiry are checked again.
    lease, kind, valid_until, epoch, allow_stopped = db.info["scan_transfer"]
    db.flush()
    generation = db.scalar(
        select(SourceSystem.execution_generation)
        .where(SourceSystem.id == lease.source_id)
        .with_for_update()
    )
    row = db.execute(
        select(
            SourceSystemSyncRun.status,
            SourceSystemSyncRun.execution_generation,
            SourceSystemSyncRun.lease_token,
            SourceSystemSyncRun.lease_expires_at,
        )
        .where(
            SourceSystemSyncRun.id == lease.run_id,
            SourceSystemSyncRun.source_system_id == lease.source_id,
        )
        .with_for_update()
    ).one_or_none()
    expected_generation = lease.generation + (kind == "failure")
    if (
        generation != expected_generation
        or row is None
        or row.execution_generation != lease.generation
    ):
        raise LeaseLost()
    if kind == "park":
        if (
            row.status != "queued"
            or row.lease_token is not None
            or row.lease_expires_at is not None
        ):
            raise LeaseLost()
    else:
        from app.unity_catalog.sync.staging_model import (
            StagedCatalogWork,
            StagedDiscovery,
        )

        child = db.execute(
            select(
                StagedCatalogWork.status,
                StagedCatalogWork.token,
                StagedCatalogWork.attempt,
                StagedCatalogWork.epoch,
                StagedDiscovery.epoch.label("current_epoch"),
            )
            .join(StagedDiscovery, StagedDiscovery.run_id == StagedCatalogWork.run_id)
            .where(
                StagedCatalogWork.id == lease.child_id,
                StagedCatalogWork.run_id == lease.run_id,
            )
            .with_for_update(of=StagedCatalogWork)
        ).one_or_none()
        allowed = (
            {"revoked"}
            if kind in {"failure", "epoch"}
            else {"queued", "complete", "failed"}
        )
        if (
            child is None
            or child.status not in allowed
            or child.token is not None
            or child.attempt != lease.child_attempt
            or child.epoch != epoch
            or child.current_epoch != epoch + (kind == "epoch")
            or row.status != ("failed" if kind == "failure" else "queued")
        ):
            raise LeaseLost()
    if database_now(db) >= valid_until or (not allow_stopped and lease.should_stop()):
        raise LeaseLost()
    if not allow_stopped:
        from app.external_applications.scan_service import authorize_execution

        authorize_execution(db, lease.run_id)
    coordination_metric("transfer_fences")


@contextmanager
def _maintain_staged(
    lease: RunLease, factory: Callable[[], Session]
) -> Generator[Callable[[], None]]:
    # A short conditional renewal is shared by foreground boundaries and a thread during slow provider calls.
    stopped = Event()

    def renew() -> None:
        # A due check avoids opening a transaction for fast object or page boundaries.
        if not renewal_due(lease):
            return
        with coordination("heartbeat"):
            try:
                with factory() as db, db.begin():
                    db.info["scan_commit_purpose"] = "heartbeat"
                    fenced_run(db, lease, defer_locked=True)
                    renew_if_due(db, lease)
            except RenewalDeferred:
                # Contention is not lost ownership or a renewal: the next attempt must recheck database-time expiry.
                coordination_metric("heartbeat_deferred_ownership")
                raise
            except ScanCancelled:
                coordination_metric("heartbeat_stopped")
                raise
            except LeaseLost:
                coordination_metric("heartbeat_rejected")
                raise
            except DBAPIError:
                coordination_metric("heartbeat_database_failures")
                raise
            except Exception:
                coordination_metric("heartbeat_authority_or_setup_failures")
                raise

    def heartbeat() -> None:
        # Peer recovery stays periodic even when foreground batches have already renewed this owner.
        maintenance_interval = min(30.0, lease.seconds / 3)
        next_maintenance = monotonic() + maintenance_interval
        while not stopped.wait(
            max(
                0.01,
                min(
                    heartbeat_interval(lease)
                    - (monotonic() - lease.schedule.last_renewed),
                    next_maintenance - monotonic(),
                ),
            )
        ):
            if lease.should_stop():
                return
            try:
                with measure_scan(lease.run_id, role="heartbeat") as measurement:
                    from app.source_systems.telemetry_store import register

                    register(measurement)
                    measurement.status = "heartbeat"
                    renew()
                if monotonic() >= next_maintenance:
                    from app.core.config import job_settings
                    from app.source_systems.jobs import fail_stale_syncs

                    # A short Unity lease must not shorten legacy peers with no persisted expiry.
                    fail_stale_syncs(
                        job_settings(),
                        session_factory=factory,
                    )
                    next_maintenance = monotonic() + maintenance_interval
            except RenewalDeferred:
                # Bound retry frequency while a fenced transaction is already making progress.
                if stopped.wait(min(1, heartbeat_interval(lease))):
                    return
                continue
            except ScanCancelled:
                # Graceful shutdown is not lost ownership; the foreground may still queue safe recovery bookkeeping.
                return
            except DBAPIError as error:
                if sqlstate(error) in RETRYABLE_TRANSACTION_STATES:
                    if stopped.wait(min(1, heartbeat_interval(lease) / 4)):
                        return
                    continue
                emit_scan(
                    "scan.heartbeat_error",
                    logging.ERROR,
                    error=error,
                    error_type=type(error).__name__,
                )
                lease.schedule.lost.set()
                return
            except Exception as error:
                if not isinstance(error, LeaseLost):
                    emit_scan(
                        "scan.heartbeat_error",
                        logging.ERROR,
                        error=error,
                        error_type=type(error).__name__,
                    )
                lease.schedule.lost.set()
                return

    def check() -> None:
        # Local failures and cancellation are immediate; the next mutating transaction still revalidates database authority.
        if lease.schedule.lost.is_set() or lease.schedule.closed.is_set():
            raise LeaseLost()
        if lease.should_stop():
            raise ScanCancelled()
        try:
            renew()
        except RenewalDeferred:
            # Foreground remote boundaries cannot authorize writes; the following transaction still uses its blocking fence.
            pass

    thread = Thread(
        target=lease.log_context("heartbeat")(heartbeat),
        name="unity-scan-heartbeat",
        daemon=True,
    )
    thread.start()
    try:
        yield check
    finally:
        stopped.set()
        lease.schedule.closed.set()
        thread.join(timeout=1)


@contextmanager
def maintain_lease(
    lease: RunLease, factory: Callable[[], Session]
) -> Generator[Callable[[], None]]:
    # Smaller connectors retain their established renewal behavior.
    if lease.staged:
        with _maintain_staged(lease, factory) as check:
            yield check
        return
    # Long discovery/staging calls renew ownership independently, without holding a source transaction open.
    stopped = Event()

    def heartbeat() -> None:
        # A crashed process stops renewing; driver/ownership failures never expose connection details in logs.
        while not stopped.wait(min(30.0, lease.seconds / 3)):
            if lease.should_stop():
                return
            try:
                with measure_scan(lease.run_id, role="heartbeat") as measurement:
                    from app.source_systems.telemetry_store import register

                    register(measurement)
                    measurement.status = "heartbeat"
                    with coordination("heartbeat"), factory() as db, db.begin():
                        db.info["scan_commit_purpose"] = "heartbeat"
                        fenced_run(db, lease)
                from app.core.config import job_settings
                from app.source_systems.jobs import fail_stale_syncs

                # A busy worker still recovers abandoned peers rather than postponing recovery until discovery ends.
                fail_stale_syncs(
                    job_settings(),
                    session_factory=factory,
                )
            except DBAPIError as error:
                # A live batch may hold the Source lock. Retry a rolled-back contention failure
                # on the next heartbeat; every write still verifies generation, token and expiry.
                if sqlstate(error) in RETRYABLE_TRANSACTION_STATES:
                    continue
                emit_scan(
                    "scan.heartbeat_error",
                    logging.ERROR,
                    error=error,
                    error_type=type(error).__name__,
                )
                lease.schedule.lost.set()
                return
            except Exception as error:
                if not isinstance(error, (LeaseLost, ScanCancelled)):
                    emit_scan(
                        "scan.heartbeat_error",
                        logging.ERROR,
                        error=error,
                        error_type=type(error).__name__,
                    )
                lease.schedule.lost.set()
                return

    @coordinated("owner_check")
    def check() -> None:
        # Boundary checks also renew during fast scans and fail closed after a background heartbeat failure.
        if lease.schedule.lost.is_set():
            raise LeaseLost()
        with factory() as db, db.begin():
            db.info["scan_commit_purpose"] = "owner_check"
            fenced_run(db, lease)

    thread = Thread(
        target=lease.log_context("heartbeat")(heartbeat),
        name="source-scan-heartbeat",
        daemon=True,
    )
    thread.start()
    try:
        yield check
    finally:
        stopped.set()
        thread.join(timeout=1)


def retry_unit[Result](lease: RunLease, operation: Callable[[], Result]) -> Result:
    # Retry explicitly aborted transactions only; ambiguous connection/commit failures require a new run.
    for attempt in range(3):
        if lease.should_stop():
            raise ScanCancelled()
        try:
            return operation()
        except DBAPIError as error:
            if sqlstate(error) not in RETRYABLE_TRANSACTION_STATES or attempt == 2:
                raise
            # The failed transaction has unwound. Report the existing decision without changing its backoff.
            emit_scan(
                "scan.retry_scheduled",
                logging.WARNING,
                retry_kind="database_transaction",
                reason_code="transaction_contention",
                transaction_attempt=attempt + 2,
                delay_ms=50 * (attempt + 1),
            )
            sleep(0.05 * (attempt + 1))
    raise AssertionError("Unreachable retry boundary")
