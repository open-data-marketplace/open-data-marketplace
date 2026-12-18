"""Catalog work schedules the existing accepted-epoch engine across fenced processes."""

import logging
from collections.abc import Callable
from contextlib import ExitStack
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from time import monotonic, sleep
from typing import TYPE_CHECKING
from uuid import uuid4

from sqlalchemy import exists, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, aliased, load_only

from app.audit.scan_activity import scan_session
from app.connectors.errors import ConnectorCancelledError
from app.core.config import JobSettings, unity_staging_settings
from app.source_systems.execution_lease import (
    DiscoveryDeferred,
    FilterConfigurationChanged,
    LeaseLost,
    RunLease,
    ScanCancelled,
    database_now,
    fenced_run,
    maintain_lease,
    pinned_filter_group_revisions,
    transfer_lease,
)
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.source_systems.progress import record_activity
from app.source_systems.scan_logging import emit_scan
from app.source_systems.telemetry import (
    coordinated,
    coordination_metric,
    measure_scan,
    phase,
)
from app.unity_catalog.sync.staging_model import (
    StagedCatalogWork,
    StagedDiscovery,
    StagedPopulation,
    UnityProviderQuota,
)
from app.unity_catalog.sync.staging_store import StagingLimit, StagingStore, digest

if TYPE_CHECKING:
    from app.unity_catalog.connector.staging import UnityStagedDiscovery


# A local scheduling hint never authorizes a claim or commit; the ordinary ready queue still gets its turn.
dispatch_delay: ContextVar[float | None] = ContextVar(
    "unity_dispatch_delay", default=None
)


def blocked_parent():
    # A parent cannot take over its children or enter the identity barrier before all catalog quanta finish.
    return exists().where(
        StagedCatalogWork.run_id == SourceSystemSyncRun.id,
        StagedCatalogWork.status.in_(("queued", "running")),
    )


def park(store: StagingStore) -> None:
    # Relinquishing the coordinator is atomic; delayed coordinator writes lose their token immediately.
    with store.transaction() as (db, run):
        run.status = "queued"
        run.lease_token = run.lease_expires_at = None
        record_activity(
            run,
            "reading",
            "Catalog discovery scheduled; catalog workers will continue discovery.",
        )
        # This intentional ownership transfer has already been source-fenced in this transaction.
        transfer_lease(db, store.context.lease, "park")
    raise DiscoveryDeferred()


def coordinate(discovery: "UnityStagedDiscovery") -> None:
    # Root enumeration is pinned once per accepted epoch; children never rediscover or expand catalog authority.
    store = discovery.store
    with store.factory() as db:
        state = db.get_one(StagedDiscovery, store.context.run_id)
        enabled, discovering = (
            bool(state.dispatch.get("enabled")),
            state.phase == "discovery",
        )
    # Serial controls and parallel scans must honor the same configured provider request budget.
    install_budget(discovery)
    if not enabled:
        return
    if not discovering:
        return
    checkpoint = store.next_population(root_only=True)
    if checkpoint is not None:
        discovery.discover_page(checkpoint)
        park(store)
    with store.transaction() as (db, run):
        state = db.get_one(StagedDiscovery, run.id)
        # Only authorized descriptors already committed by the root page produce child work.
        descriptors = (
            select(
                StagedPopulation.run_id,
                SourceSystemSyncRun.source_system_id,
                StagedPopulation.epoch,
                func.encode(
                    func.sha256(func.convert_to(StagedPopulation.catalog, "UTF8")),
                    "hex",
                ),
                StagedPopulation.catalog,
            )
            .join(
                SourceSystemSyncRun, SourceSystemSyncRun.id == StagedPopulation.run_id
            )
            .where(
                StagedPopulation.run_id == run.id,
                StagedPopulation.epoch == state.epoch,
                StagedPopulation.operation == "schemas",
                StagedPopulation.status == "pending",
            )
            .distinct()
        )
        db.execute(
            insert(StagedCatalogWork)
            .from_select(
                ["run_id", "source_id", "epoch", "catalog_key", "catalog"],
                descriptors,
            )
            .on_conflict_do_nothing(constraint="uq_staged_catalog_work")
        )
        pending = db.scalar(
            select(
                exists().where(
                    StagedCatalogWork.run_id == run.id,
                    StagedCatalogWork.epoch == state.epoch,
                    StagedCatalogWork.status.in_(("queued", "running")),
                )
            )
        )
    if pending:
        park(store)


def claim(
    factory: Callable[[], Session], settings: JobSettings, stopped: Callable[[], bool]
) -> RunLease | None:
    # One short scheduling lock coordinates capacity across processes; no provider I/O holds it.
    dispatch_delay.set(None)
    limits = unity_staging_settings()
    with factory() as db:
        if not db.scalar(
            select(exists().where(StagedCatalogWork.status.in_(("queued", "running"))))
        ):
            return None
    with factory() as db, db.begin():
        db.execute(text("SELECT pg_advisory_xact_lock(73492018)"))
        now = database_now(db)
        # Expired owners do not consume capacity; replacement still follows source-first locking.
        active = (
            select(StagedCatalogWork)
            .where(
                StagedCatalogWork.status == "running",
                StagedCatalogWork.lease_expires_at > now,
            )
            .subquery()
        )
        if (
            db.scalar(select(func.count()).select_from(active)) or 0
        ) >= limits.discovery_global_limit:
            return None
        from app.source_systems.jobs import earlier_source_request

        eligible = (
            select(StagedCatalogWork.id, StagedCatalogWork.source_id)
            .join(SourceSystem, SourceSystem.id == StagedCatalogWork.source_id)
            .join(
                SourceSystemSyncRun, SourceSystemSyncRun.id == StagedCatalogWork.run_id
            )
            .join(StagedDiscovery, StagedDiscovery.run_id == StagedCatalogWork.run_id)
            .where(
                or_(
                    StagedCatalogWork.status == "queued",
                    (StagedCatalogWork.status == "running")
                    & (StagedCatalogWork.lease_expires_at <= now),
                ),
                SourceSystemSyncRun.status == "queued",
                ~earlier_source_request(),
                StagedCatalogWork.epoch == StagedDiscovery.epoch,
                StagedDiscovery.phase == "discovery",
                select(func.count())
                .select_from(active)
                .where(active.c.source_id == StagedCatalogWork.source_id)
                .scalar_subquery()
                < limits.discovery_source_limit,
                select(func.count())
                .select_from(active)
                .where(active.c.run_id == StagedCatalogWork.run_id)
                .scalar_subquery()
                < limits.discovery_run_limit,
            )
            .order_by(StagedCatalogWork.updated_at, StagedCatalogWork.id)
            .limit(1)
        )
        candidate = db.execute(
            eligible.with_for_update(skip_locked=True, of=SourceSystem)
        ).first()
        if candidate is None:
            # Distinguish brief ownership contention from no work/capacity. The probe holds no lock and cannot grant ownership.
            if limits.discovery_contention_retry_seconds is not None and db.scalar(
                select(
                    eligible.order_by(None)
                    .where(
                        SourceSystem.is_active.is_(True),
                        SourceSystem.is_deleting.is_(False),
                    )
                    .exists()
                )
            ):
                dispatch_delay.set(limits.discovery_contention_retry_seconds)
                coordination_metric("dispatch_source_contention")
            return None
        source = db.scalar(
            select(SourceSystem)
            .where(SourceSystem.id == candidate.source_id)
            .with_for_update(skip_locked=True, of=SourceSystem)
        )
        if source is None:
            return None
        child = db.get_one(StagedCatalogWork, candidate.id)
        # A yielding catalog also admits older ready parents, including smaller connectors, through the normal FIFO queue.
        pending, running = aliased(SourceSystemSyncRun), aliased(SourceSystemSyncRun)
        preceding = aliased(SourceSystemSyncRun)
        older_coordinator = exists().where(
            pending.status == "queued",
            pending.id != child.run_id,
            # A later same-Source request cannot block the children of its predecessor.
            ~exists().where(
                preceding.source_system_id == pending.source_system_id,
                preceding.id < pending.id,
                preceding.status.in_(("queued", "running")),
            ),
            pending.updated_at
            <= func.greatest(
                child.updated_at,
                select(SourceSystemSyncRun.updated_at)
                .where(SourceSystemSyncRun.id == child.run_id)
                .scalar_subquery(),
            ),
            ~exists().where(
                StagedCatalogWork.run_id == pending.id,
                StagedCatalogWork.status.in_(("queued", "running")),
            ),
            ~exists().where(
                running.source_system_id == pending.source_system_id,
                running.status == "running",
            ),
        )
        if db.scalar(select(older_coordinator)):
            return None
        scheduling_wait = (
            max(0, (now - child.updated_at).total_seconds())
            if child.status == "queued"
            else None
        )
        run = db.scalars(
            select(SourceSystemSyncRun)
            .where(SourceSystemSyncRun.id == child.run_id)
            .options(
                load_only(
                    SourceSystemSyncRun.id,
                    SourceSystemSyncRun.source_system_id,
                    SourceSystemSyncRun.status,
                    SourceSystemSyncRun.execution_generation,
                    SourceSystemSyncRun.log_correlation_id,
                    SourceSystemSyncRun.mapping_snapshot,
                )
            )
        ).one()
        state = db.get_one(StagedDiscovery, run.id)
        # A cancellation or epoch restart may have committed after selection but before the source lock.
        if (
            run.status != "queued"
            or state.phase != "discovery"
            or child.epoch != state.epoch
            or not source.is_active
            or run.execution_generation != source.execution_generation
            or not (
                child.status == "queued"
                or (
                    child.status == "running"
                    and child.lease_expires_at is not None
                    and child.lease_expires_at <= database_now(db)
                )
            )
        ):
            return None
        # Catalog children and their coordinator share the same immutable recovery contract.
        from app.source_systems.scan_performance import staged_lease_seconds

        seconds = staged_lease_seconds(db, run.id, settings)
        token = str(uuid4())
        child.status, child.token = "running", token
        child.attempt += 1
        child.heartbeat_at, child.lease_expires_at = (
            now,
            now + timedelta(seconds=seconds),
        )
        return RunLease(
            run.id,
            source.id,
            source.execution_generation,
            token,
            seconds,
            stopped,
            child.id,
            child.attempt,
            staged=True,
            scheduling_wait_seconds=scheduling_wait,
            log_correlation_id=run.log_correlation_id,
            filter_group_revisions=pinned_filter_group_revisions(run.mapping_snapshot),
        )


def finish_quantum(store: StagingStore) -> str:
    # Checkpoint progress and queue fairness commit together; huge catalogs return behind waiting siblings.
    with store.transaction() as (db, run):
        child = db.get_one(StagedCatalogWork, store.context.lease.child_id)
        pending = db.scalar(
            select(
                exists().where(
                    StagedPopulation.run_id == run.id,
                    StagedPopulation.epoch == child.epoch,
                    func.md5(StagedPopulation.catalog) == func.md5(child.catalog),
                    StagedPopulation.catalog == child.catalog,
                    StagedPopulation.status == "pending",
                )
            )
        )
        failed = db.scalar(
            select(
                exists().where(
                    StagedPopulation.run_id == run.id,
                    StagedPopulation.epoch == child.epoch,
                    func.md5(StagedPopulation.catalog) == func.md5(child.catalog),
                    StagedPopulation.catalog == child.catalog,
                    StagedPopulation.status.not_in(
                        ("pending", "complete", "excluded", "not_requested")
                    ),
                )
            )
        )
        child.status = "queued" if pending else "failed" if failed else "complete"
        child.diagnostic = "incomplete_catalog" if failed else None
        child.token = child.lease_expires_at = None
        child.updated_at = database_now(db)
        record_activity(
            run,
            "reading",
            "Catalog discovery checkpoint saved.",
        )
        transfer_lease(db, store.context.lease, "child")
        status = child.status
    return status


def process_catalog(
    factory: Callable[[], Session], settings: JobSettings, stopped: Callable[[], bool]
) -> bool:
    # The existing worker consumes either a child quantum or ordinary coordinator/application work.
    def operational() -> Session:
        return scan_session(factory)

    from time import perf_counter

    claim_started = perf_counter()
    # Successful child claims belong to this scan; empty admission polling stays background traffic.
    with ExitStack() as logs, measure_scan(0, role="claim") as claim_measurement:
        coordination_metric("catalog_claim_attempts")
        lease = claim(operational, settings, stopped)
        if lease is None:
            coordination_metric("catalog_claim_no_ownership")
            claim_measurement.status = "empty"
        else:
            logs.enter_context(lease.log_context("catalog"))
            from app.source_systems.telemetry_store import register
            from app.source_systems.worker_activity import bind_claim

            bind_claim(
                lease.run_id,
                lease.source_id,
                lease.child_id,
                lease.child_attempt,
                lease.scheduling_wait_seconds,
            )
            claim_measurement.run_id = lease.run_id
            claim_measurement.status = "claimed"
            register(claim_measurement)
    claim_seconds = perf_counter() - claim_started
    if lease is None:
        return False
    from app.connectors import create_default_registry
    from app.source_systems.sync_service import prepare_scan
    from app.unity_catalog.connector.connector import UnityCatalogMetadataConnector
    from app.unity_catalog.connector.staging import UnityStagedDiscovery

    # Only detached immutable inputs and transport resources survive across independently committed pages.
    connector = None
    # Child processes resolve identity from their own claim, independently of the coordinator.
    with (
        lease.log_context("catalog"),
        measure_scan(lease.run_id) as measurement,
        phase("catalog_quantum"),
    ):
        emit_scan("scan.started", status="running", phase="catalog_quantum")
        from app.source_systems.worker_activity import bind_claim

        bind_claim(
            lease.run_id,
            lease.source_id,
            lease.child_id,
            lease.child_attempt,
            lease.scheduling_wait_seconds,
        )
        started, pages, payload_bytes = monotonic(), 0, 0
        reason = "failure"
        cancellation_detected: float | None = None
        try:
            with maintain_lease(lease, operational):
                coordination_metric("claim_seconds", claim_seconds)
                coordination_metric("catalog_claims")
                if lease.scheduling_wait_seconds is not None:
                    coordination_metric(
                        "scheduling_wait_upper_bound_seconds",
                        lease.scheduling_wait_seconds,
                    )
                    coordination_metric(
                        "max_scheduling_wait_upper_bound_seconds",
                        lease.scheduling_wait_seconds,
                    )
                coordination_metric("catalog_preparations")
                context, connector = prepare_scan(
                    lease.run_id,
                    lease=lease,
                    session_factory=operational,
                    registry=create_default_registry(),
                    settings=settings,
                )
                assert isinstance(connector, UnityCatalogMetadataConnector)
                store = StagingStore(context, operational, unity_staging_settings())
                store.unit(store.initialize)
                discovery = UnityStagedDiscovery(store, connector)
                install_budget(discovery)
                with operational() as db:
                    catalog = db.get_one(StagedCatalogWork, lease.child_id).catalog
                while True:
                    # Quotas and every page transaction still perform current authority/configuration/attempt checks.
                    if stopped():
                        raise ScanCancelled()
                    if pages >= store.settings.discovery_quantum_pages:
                        reason = "pages"
                        break
                    if (
                        pages
                        and monotonic() - started
                        >= store.settings.discovery_quantum_seconds
                    ):
                        reason = "time"
                        break
                    if (
                        pages
                        and payload_bytes >= store.settings.discovery_quantum_bytes
                    ):
                        reason = "bytes"
                        break
                    checkpoint = store.next_population(catalog=catalog)
                    if checkpoint is None:
                        reason = "completed"
                        break
                    if (
                        pages
                        and monotonic() - started
                        >= store.settings.discovery_quantum_seconds
                    ):
                        reason = "time"
                        break
                    size = discovery.discover_page(checkpoint)
                    if size is None:
                        # Epoch restart already revoked this attempt and durably parked new root work.
                        reason = "epoch_restart"
                        return True
                    pages += 1
                    payload_bytes += size
                status = finish_quantum(store)
                if status != "queued":
                    reason = "completed" if status == "complete" else "incomplete"
                measurement.comparison.update(
                    child_id=lease.child_id,
                    child_attempt=lease.child_attempt,
                    process_kind="catalog_quantum",
                )
                measurement.status = "catalog_quantum"
        except DBAPIError as error:
            # Ambiguous commits retain the attempt until expiry; the next owner reads durable page receipts/checkpoints.
            from app.core.database.errors import RETRYABLE_TRANSACTION_STATES, sqlstate

            state = sqlstate(error)
            retryable = (
                error.connection_invalidated
                or state is None
                or state.startswith("08")
                or state in RETRYABLE_TRANSACTION_STATES
            )
            reason = "database_retry" if retryable else "failure"
            if not retryable:
                fail_catalog(operational, lease, error)
            else:
                # The pending claim remains recoverable on expiry, without pretending a retry ran.
                emit_scan(
                    "scan.interrupted",
                    logging.WARNING,
                    reason_code="catalog_database_deferral",
                )
        except (ScanCancelled, ConnectorCancelledError):
            # Shutdown and HTTP cancellation relinquish at a safe boundary; cancelled/replaced runs reject this handoff.
            cancellation_detected = monotonic()
            reason = "cancelled"
            try:
                with operational() as db, db.begin():
                    fenced_run(db, lease, allow_stopped=True)
                    child = db.get_one(StagedCatalogWork, lease.child_id)
                    child.status, child.token, child.lease_expires_at = (
                        "queued",
                        None,
                        None,
                    )
                    child.updated_at = database_now(db)
                    transfer_lease(db, lease, "child", allow_stopped=True)
            except LeaseLost:
                emit_scan(
                    "scan.interrupted", logging.WARNING, reason_code="ownership_lost"
                )
            else:
                emit_scan(
                    "scan.interrupted", status="queued", reason_code="catalog_requeue"
                )
        except LeaseLost:
            # Cancellation, expiry and takeover own the outcome; old attempts cannot stage or release new work.
            reason = "ownership_lost"
            emit_scan("scan.interrupted", logging.WARNING, reason_code="ownership_lost")
        except Exception as error:
            # An authorization veto or unrecoverable failure never certifies incomplete scope.
            fail_catalog(operational, lease, error)
        finally:
            if connector is not None:
                connector.close()
            elapsed = monotonic() - started
            coordination_metric("quantum_count")
            coordination_metric("quantum_pages", pages)
            coordination_metric("quantum_payload_bytes", payload_bytes)
            coordination_metric("quantum_seconds", elapsed)
            coordination_metric("max_quantum_seconds", elapsed)
            coordination_metric(f"quantum_page_count_{pages}")
            coordination_metric("quantum_yield_" + reason)
            if cancellation_detected is not None:
                coordination_metric(
                    "quantum_cancel_cleanup_seconds",
                    monotonic() - cancellation_detected,
                )
            if measurement.status == "unknown":
                measurement.status = "catalog_" + reason
    return True


def fail_catalog(
    factory: Callable[[], Session], lease: RunLease, error: Exception | None = None
) -> None:
    # Terminal bookkeeping may record a live veto, but cannot apply any additional metadata under revoked authority.
    try:
        with factory() as db, db.begin():
            run = fenced_run(db, lease, allow_stopped=True)
            code = (
                error.code
                if isinstance(error, FilterConfigurationChanged)
                else "catalog_worker_failed"
            )
            message = (
                error.message
                if isinstance(error, FilterConfigurationChanged)
                else "Catalog discovery failed; retained staging is available for investigation"
            )
            from app.source_systems.scan_diagnostics import (
                exception_code,
                failure_message,
            )
            from app.source_systems.scan_history import record_failure

            if error is not None and exception_code(error) != "unknown_failure":
                code = exception_code(error)
            message = failure_message(code)
            record_failure(db, run, code, "read_metadata")
            run.inventory_complete = False
            run.status, run.error_code = "failed", code
            run.error_message = message
            run.completed_at = database_now(db)
            source = db.get_one(SourceSystem, lease.source_id)
            source.execution_generation += 1
            from app.external_applications.scan_service import finish_receipt

            finish_receipt(db, run)
            revoke_children(db, run.id)
            record_activity(
                run,
                "failed",
                message
                if isinstance(error, FilterConfigurationChanged)
                else "Catalog discovery stopped safely. Review scan history before retrying.",
                level="error",
            )
            transfer_lease(db, lease, "failure", allow_stopped=True)
    except LeaseLost:
        # A newer owner or explicit cancellation owns the terminal outcome.
        emit_scan("scan.interrupted", logging.WARNING, reason_code="ownership_lost")
    except Exception as persistence_error:
        emit_scan(
            "scan.failure_persistence_error",
            logging.ERROR,
            error=persistence_error,
            error_type=type(persistence_error).__name__,
        )
        raise
    else:
        from app.connectors.errors import ConnectorError
        from app.external_applications.scan_service import ScanAuthorizationLost

        emit_scan(
            "scan.failed",
            logging.ERROR,
            status="failed",
            reason_code=code,
            error_type=type(error).__name__ if error is not None else None,
            error=error
            if not isinstance(error, (ConnectorError, ScanAuthorizationLost))
            else None,
        )


def revoke_children(db: Session, run_id: int) -> None:
    # Cancellation and epoch changes revoke every delayed writer while retaining evidence for retention.
    db.query(StagedCatalogWork).filter(
        StagedCatalogWork.run_id == run_id,
        StagedCatalogWork.status.in_(("queued", "running")),
    ).update(
        {
            StagedCatalogWork.status: "revoked",
            StagedCatalogWork.token: None,
            StagedCatalogWork.lease_expires_at: None,
        },
        synchronize_session=False,
    )


def install_budget(discovery: "UnityStagedDiscovery") -> None:
    # Endpoint-based coordination deliberately spans credential variants and Source System registrations.
    store = discovery.store
    configuration = store.context.configuration
    options = configuration.connection_options_json
    from app.unity_catalog.configuration import UnityCatalogConnectionOptions

    protocol = (
        options.protocol
        if isinstance(options, UnityCatalogConnectionOptions)
        else "https"
    )
    group = (
        options.quota_group
        if isinstance(options, UnityCatalogConnectionOptions)
        else None
    )
    key = digest(
        ["group", group]
        if group
        else [protocol, configuration.host.lower().rstrip("."), configuration.port]
    )

    from app.source_systems.telemetry import measured_cost

    @measured_cost("quota_database")
    def reservation(
        deadline: float, *, count_request: bool
    ) -> tuple[datetime, datetime, datetime | None]:
        # Allocate one ordered slot while holding the shared quota row; waiting callers cannot repeatedly lose a gate race.
        from app.connectors.errors import ConnectorConnectionError

        with store.transaction() as (db, run):
            db.info["scan_commit_purpose"] = "quota"
            quota = db.scalar(
                select(UnityProviderQuota)
                .where(UnityProviderQuota.key == key)
                .with_for_update()
            )
            if quota is None:
                db.execute(
                    insert(UnityProviderQuota).values(key=key).on_conflict_do_nothing()
                )
                quota = db.scalars(
                    select(UnityProviderQuota)
                    .where(UnityProviderQuota.key == key)
                    .with_for_update()
                ).one()
            now = database_now(db)
            slot = max(
                v
                for v in (now, quota.next_request_at, quota.cooldown_until)
                if v is not None
            )
            if (slot - now).total_seconds() >= deadline - monotonic():
                raise ConnectorConnectionError()
            if count_request:
                state = db.get_one(StagedDiscovery, run.id)
                count = state.dispatch.get("requests", 0)
                assert isinstance(count, int)
                if count >= store.settings.max_requests:
                    raise StagingLimit()
                state.dispatch = {**state.dispatch, "requests": count + 1}
                quota.requests += 1
                coordination_metric("quota_reservations")
            # Registrations sharing the endpoint cannot multiply or override a stricter queued/running budget.
            active_rate = db.scalar(
                select(
                    func.min(
                        SourceSystemSyncRun.performance_settings[
                            "request_rate"
                        ].as_float()
                    )
                ).where(
                    SourceSystemSyncRun.status.in_(("queued", "running")),
                    SourceSystemSyncRun.performance_settings["quota_scope"].as_string()
                    == key,
                )
            )
            rate = min(
                store.settings.provider_requests_per_second,
                active_rate or store.settings.provider_requests_per_second,
            )
            from app.source_systems.telemetry import current_scan

            if (measurement := current_scan.get()) is not None:
                for prefix, operation in (("min_", min), ("max_", max)):
                    name = prefix + "effective_request_rate"
                    measurement.coordination[name] = operation(
                        measurement.coordination.get(name, rate), rate
                    )
            quota.next_request_at = slot + timedelta(seconds=1 / rate)
            return slot, now, quota.cooldown_until

    @coordinated("quota")
    @measured_cost("quota_wait_inclusive")
    def before(deadline: float) -> None:
        # A reservation is a bounded scheduling claim, never permission to persist metadata after revocation.
        from app.connectors.errors import ConnectorConnectionError

        slot, now, cooldown_until = reservation(deadline, count_request=True)
        while True:
            waiting = monotonic()
            wake = min(deadline, waiting + max(0, (slot - now).total_seconds()))
            while True:
                remaining = wake - monotonic()
                if remaining <= 0:
                    break
                if store.context.lease.should_stop():
                    raise ScanCancelled()
                sleep(min(remaining, 0.1))
            waited = monotonic() - waiting
            coordination_metric("quota_wait_seconds", waited)
            coordination_metric(
                "provider_cooldown_seconds",
                min(waited, max(0, (cooldown_until - now).total_seconds()))
                if cooldown_until is not None
                else 0,
            )
            if monotonic() >= deadline:
                raise ConnectorConnectionError()
            preflight_started = monotonic()
            from app.source_systems.worker_activity import state as worker_state

            with (
                worker_state("quota_database"),
                store.transaction(read_only=True) as (db, _),
            ):
                # This current authority/cooldown check releases its connection before the actual provider request.
                quota = db.scalars(
                    select(UnityProviderQuota)
                    .where(UnityProviderQuota.key == key)
                    .with_for_update()
                ).one()
                now = database_now(db)
                rebook = (
                    quota.cooldown_until is not None and quota.cooldown_until > slot
                )
                ready = now >= slot
            coordination_metric(
                "quota_database_seconds", monotonic() - preflight_started
            )
            if rebook:
                # A later Retry-After invalidates the old slot; preserve spacing without charging the same HTTP attempt twice.
                coordination_metric("quota_rebookings")
                slot, now, cooldown_until = reservation(deadline, count_request=False)
            elif ready:
                return

    @measured_cost("quota_database")
    @measured_cost("quota_wait_inclusive")
    def cooldown(seconds: float, retry_after: str | None) -> None:
        # Even the final failed retry publishes Retry-After for every process before returning its error.
        with store.transaction() as (db, _):
            quota = db.scalar(
                select(UnityProviderQuota)
                .where(UnityProviderQuota.key == key)
                .with_for_update()
            )
            assert quota is not None
            now = database_now(db)
            until = now + timedelta(seconds=seconds)
            # Absolute Retry-After dates use database time; a fast worker clock cannot shorten shared provider authority.
            if retry_after is not None:
                try:
                    float(retry_after)
                except ValueError:
                    try:
                        parsed = parsedate_to_datetime(retry_after)
                        if parsed.tzinfo is None:
                            parsed = parsed.replace(tzinfo=UTC)
                        until = max(now, parsed.astimezone(UTC).replace(tzinfo=None))
                    except (ValueError, TypeError, OverflowError):
                        pass
            quota.cooldown_until = max(quota.cooldown_until or until, until)

    discovery.connector._client.before_request = before
    discovery.connector._client.shared_cooldown = cooldown
