"""Durable scheduler and stale-worker safety against isolated PostgreSQL."""

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier, Event
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import SecretStr
from sqlalchemy import delete, func, select

from app.assets import source_sync_service as source_sync
from app.assets.model import Asset
from app.assets.service import _utcnow
from app.audit.model import AuditRecord
from app.connectors.models import DiscoveryBatch
from app.connectors.mysql.mapping import MySQLSyncPolicy
from app.core.config import JobSettings
from app.core.credentials import encrypt_password
from app.core.database.session import SessionLocal, engine
from app.source_systems import sync_service
from app.source_systems.execution_lock import source_execution_lock
from app.source_systems.jobs import fail_stale_syncs, process_next_sync
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
    SourceSystemSyncSchedule,
)
from app.source_systems.scheduler import schedule_due_syncs
from app.source_systems.sync_service import run_source_system_sync
from tests.asset_history_fixtures import delete_test_assets

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL *_test database",
)
SECRET = "synthetic-job-password"


def audit_count():
    # Operational queue, scheduler, failure and recovery paths must create no audit receipts.
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(AuditRecord))


@pytest.fixture
def source_id() -> Generator[int, None, None]:
    with SessionLocal() as db, db.begin():
        code = f"jobs_{uuid4().hex[:12]}"
        source = SourceSystem(code=code, name=code, source_type="mysql")
        db.add(source)
        db.flush()
        identifier = source.id
        db.add(
            SourceSystemConnection(
                source_system_id=identifier,
                connector_type="mysql",
                host="localhost",
                port=3306,
                username="test",
                encrypted_password=encrypt_password(SecretStr(SECRET)),
                is_enabled=True,
            )
        )
    try:
        yield identifier
    finally:
        with SessionLocal() as db, db.begin():
            # Release this fixture's active snapshot before removing its Source System and owned policies.
            source = db.get_one(SourceSystem, identifier)
            source.active_scan_policy_id = None
            db.flush()
            connection = db.connection()
            delete_test_assets(
                connection,
                list(
                    connection.scalars(
                        select(Asset.id).where(Asset.source_system_id == identifier)
                    )
                ),
            )
            for model in (
                SourceSystemSyncSchedule,
                SourceSystemSyncRun,
                SourceSystemConnection,
            ):
                db.execute(delete(model).where(model.source_system_id == identifier))
            db.execute(delete(SourceSystem).where(SourceSystem.id == identifier))


def schedule(source_id, now, **kwargs):
    with SessionLocal() as db, db.begin():
        db.add(
            SourceSystemSyncSchedule(
                source_system_id=source_id,
                is_enabled=True,
                interval_minutes=10,
                next_run_at=now - timedelta(minutes=20),
                **kwargs,
            )
        )


def queued(source_id, **kwargs):
    with SessionLocal() as db, db.begin():
        run = SourceSystemSyncRun(
            source_system_id=source_id, trigger_type="manual", **kwargs
        )
        db.add(run)
        db.flush()
        return run.id


def fake_registry(monkeypatch, discovery):
    registry = MagicMock()
    registry.registered_types.return_value = ("mysql",)
    registry.create_sync_policy.side_effect = lambda _, **kwargs: MySQLSyncPolicy(
        **kwargs
    )
    registry.create.return_value.discover.side_effect = discovery
    monkeypatch.setattr(
        "app.source_systems.sync_service.create_default_registry", lambda: registry
    )
    return registry


def test_due_scheduler_is_atomic_and_advances_next_occurrence(source_id) -> None:
    now = _utcnow().replace(microsecond=0)
    schedule(source_id, now)
    before = audit_count()
    assert schedule_due_syncs(now=now) == 1
    assert schedule_due_syncs(now=now) == 0
    assert audit_count() == before
    with SessionLocal() as db:
        stored = db.scalars(
            select(SourceSystemSyncSchedule).where(
                SourceSystemSyncSchedule.source_system_id == source_id
            )
        ).one()
        assert stored.next_run_at == now + timedelta(minutes=10)
        assert stored.last_enqueued_at == now
        run = db.scalars(
            select(SourceSystemSyncRun).where(
                SourceSystemSyncRun.source_system_id == source_id
            )
        ).one()
        assert run.status == "queued" and run.trigger_type == "scheduled"
        # A scheduler has no HTTP request and generates a durable UUID at enqueue.
        from uuid import UUID

        assert run.log_correlation_id
        assert UUID(hex=run.log_correlation_id).version == 4


def test_two_schedulers_do_not_duplicate_due_job(source_id) -> None:
    now = _utcnow().replace(microsecond=0)
    schedule(source_id, now)
    barrier = Barrier(2)

    def tick(_):
        barrier.wait(timeout=5)
        return schedule_due_syncs(now=now)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(tick, range(2))) == 1


@pytest.mark.parametrize("skip", ["disabled", "inactive", "disabled_connection"])
def test_scheduler_ignores_or_coalesces_unavailable_sources(source_id, skip) -> None:
    now = _utcnow().replace(microsecond=0)
    schedule(source_id, now)
    with SessionLocal() as db, db.begin():
        stored = db.scalars(
            select(SourceSystemSyncSchedule).where(
                SourceSystemSyncSchedule.source_system_id == source_id
            )
        ).one()
        if skip == "disabled":
            stored.is_enabled = False
        elif skip == "inactive":
            db.get_one(SourceSystem, source_id).is_active = False
        elif skip == "disabled_connection":
            connection = db.scalars(
                select(SourceSystemConnection).where(
                    SourceSystemConnection.source_system_id == source_id
                )
            ).one()
            connection.is_enabled = False
    if skip in {"queued", "running"}:
        queued(source_id, status=skip)
    assert schedule_due_syncs(now=now) == 0
    with SessionLocal() as db:
        stored = db.scalars(
            select(SourceSystemSyncSchedule).where(
                SourceSystemSyncSchedule.source_system_id == source_id
            )
        ).one()
        assert stored.last_enqueued_at is None
        if skip != "disabled":
            assert stored.next_run_at == now + timedelta(minutes=10)


@pytest.mark.parametrize(
    ("expression", "zone"), [("invalid", "UTC"), ("0 * * * *", "Not/AZone")]
)
def test_scheduler_disables_invalid_persisted_configuration(
    source_id, expression, zone, caplog
) -> None:
    now = _utcnow()
    with SessionLocal() as db, db.begin():
        db.add(
            SourceSystemSyncSchedule(
                source_system_id=source_id,
                is_enabled=True,
                cron_expression=expression,
                timezone=zone,
                next_run_at=now - timedelta(minutes=1),
            )
        )
    assert schedule_due_syncs(now=now) == 0
    with SessionLocal() as db:
        stored = db.scalars(
            select(SourceSystemSyncSchedule).where(
                SourceSystemSyncSchedule.source_system_id == source_id
            )
        ).one()
        assert not stored.is_enabled and stored.next_run_at is None
    assert "event=schedule_invalid" in caplog.text


def test_null_next_time_is_initialized_not_enqueued_repeatedly(source_id) -> None:
    now = _utcnow().replace(microsecond=0)
    with SessionLocal() as db, db.begin():
        db.add(
            SourceSystemSyncSchedule(
                source_system_id=source_id, is_enabled=True, interval_minutes=5
            )
        )
    assert schedule_due_syncs(now=now) == 0
    assert schedule_due_syncs(now=now) == 0
    with SessionLocal() as db:
        stored = db.scalars(
            select(SourceSystemSyncSchedule).where(
                SourceSystemSyncSchedule.source_system_id == source_id
            )
        ).one()
        assert stored.next_run_at == now + timedelta(minutes=5)


def test_two_workers_execute_one_queued_run_once(source_id, monkeypatch) -> None:
    run_id = queued(source_id)
    entered, release = Event(), Event()

    def discover(scope):
        entered.set()
        assert release.wait(timeout=10)
        yield DiscoveryBatch(is_complete=True)

    registry = fake_registry(monkeypatch, discover)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(run_source_system_sync, run_id)
        try:
            assert entered.wait(timeout=5)
            with SessionLocal() as db:
                run = db.get_one(SourceSystemSyncRun, run_id)
                assert run.status == "running" and run.heartbeat_at
            with pytest.raises(HTTPException) as error:
                run_source_system_sync(run_id)
            assert error.value.status_code == 409
        finally:
            release.set()
        assert future.result(timeout=10).status == "succeeded"
    registry.create.assert_called_once()


def test_failed_worker_job_is_sanitized(source_id, monkeypatch, caplog) -> None:
    caplog.set_level("INFO", logger="app.source_systems.scan_logging")
    run_id = queued(source_id)
    before = audit_count()

    def discover(scope):
        raise RuntimeError(SECRET)

    fake_registry(monkeypatch, discover)
    assert process_next_sync()
    with SessionLocal() as db:
        run = db.get_one(SourceSystemSyncRun, run_id)
        assert run.error_message is not None
        assert run.status == "failed" and SECRET not in run.error_message
    terminal = [row for row in caplog.records if row.msg == "scan.failed"]
    assert len(terminal) == 1
    assert terminal[0].scan_fields["status"] == "failed"
    assert terminal[0].scan_trace.frames[0]["type"] == "RuntimeError"
    assert not any(row.msg == "scan.completed" for row in caplog.records)
    assert SECRET not in caplog.text
    assert audit_count() == before


def test_stale_run_is_failed_and_old_execution_is_fenced(
    source_id, monkeypatch, caplog
) -> None:
    # Durable generations permit takeover without waiting for an expired worker's advisory connection.
    run_id = queued(
        source_id, status="running", heartbeat_at=_utcnow() - timedelta(hours=1)
    )
    settings = JobSettings(stale_run_seconds=60)
    before = audit_count()
    fake_registry(monkeypatch, lambda scope: iter([DiscoveryBatch(is_complete=True)]))
    with SessionLocal() as db, source_execution_lock(db, source_id):
        assert fail_stale_syncs(settings) == 1
        replacement_id = queued(source_id)
        assert run_source_system_sync(replacement_id).status == "succeeded"
    with SessionLocal() as db:
        stale = db.get_one(SourceSystemSyncRun, run_id)
        assert stale.status == "failed" and stale.error_code == "stale_worker"
    receipt = next(row for row in caplog.records if row.msg == "scan.interrupted")
    assert receipt.scan_fields["reason_code"] == "stale_worker"
    assert receipt.scan_fields["status"] == "failed"
    assert audit_count() == before


def test_live_stale_worker_cannot_finalize_or_commit_new_batch(
    source_id, monkeypatch
) -> None:
    run_id = queued(source_id)
    entered, release = Event(), Event()

    def discover(scope):
        if not entered.is_set():
            entered.set()
            assert release.wait(timeout=10)
        yield DiscoveryBatch(is_complete=True)

    fake_registry(monkeypatch, discover)
    forbidden = MagicMock(wraps=source_sync.unseen_asset_windows)
    monkeypatch.setattr(source_sync, "unseen_asset_windows", forbidden)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(run_source_system_sync, run_id)
        try:
            assert entered.wait(timeout=5)
            with SessionLocal() as db, db.begin():
                run = db.get_one(SourceSystemSyncRun, run_id)
                run.heartbeat_at = _utcnow() - timedelta(hours=1)
                run.lease_expires_at = _utcnow() - timedelta(seconds=1)
            assert fail_stale_syncs(JobSettings(stale_run_seconds=60)) == 1
            replacement_id = queued(source_id)
            assert run_source_system_sync(replacement_id).status == "succeeded"
        finally:
            release.set()
        result = future.result(timeout=10)
    assert result.status == "failed" and result.error_code == "stale_worker"
    assert forbidden.call_count == 1  # Only the new owner's finalization may reconcile.


def test_recent_heartbeat_is_not_failed(source_id) -> None:
    run_id = queued(source_id, status="running", heartbeat_at=_utcnow())
    assert fail_stale_syncs(JobSettings(stale_run_seconds=60)) == 0
    with SessionLocal() as db:
        assert db.get_one(SourceSystemSyncRun, run_id).status == "running"


def test_shutdown_stops_at_batch_boundary_and_never_marks_missing(
    source_id, monkeypatch
) -> None:
    run_id = queued(source_id)
    stopped = Event()
    before = audit_count()
    process_batch = sync_service._batch

    def discover(scope):
        yield DiscoveryBatch(is_complete=False)
        raise AssertionError("Shutdown must not advance source discovery again")

    def stop_during_batch(*args, **kwargs):
        stopped.set()
        process_batch(*args, **kwargs)

    registry = fake_registry(monkeypatch, discover)
    monkeypatch.setattr(sync_service, "_batch", stop_during_batch)
    forbidden = MagicMock(side_effect=AssertionError("Missing detection forbidden"))
    monkeypatch.setattr(source_sync, "unseen_asset_windows", forbidden)
    result = run_source_system_sync(
        run_id, should_stop=stopped.is_set, settings=JobSettings(batch_size=7)
    )
    assert result.status == "cancelled" and result.error_code == "worker_shutdown"
    assert result.heartbeat_at is not None and result.started_at is not None
    assert result.heartbeat_at >= result.started_at
    assert registry.create.call_args.kwargs["batch_size"] == 7
    # Adapters receive the composed shutdown/lease callback, which must stop provider reads after shutdown.
    assert registry.create.call_args.kwargs["is_cancelled"]()
    assert registry.create.call_args.kwargs["connection_timeout"] == 10
    forbidden.assert_not_called()
    assert audit_count() == before


def test_rolled_back_inventory_enqueue_leaves_no_correlation(source_id):
    # Inventory and CLI use the same enqueue transaction and allocate a fresh UUID per attempt.
    from app.source_systems.jobs import enqueue_source_sync

    with SessionLocal() as db:
        first = enqueue_source_sync(
            db.get_one(SourceSystem, source_id), db, job_kind="discovery"
        )
        correlation = first.log_correlation_id
        assert correlation
        db.rollback()
    with SessionLocal() as db, db.begin():
        assert (
            db.scalar(
                select(SourceSystemSyncRun.id).where(
                    SourceSystemSyncRun.source_system_id == source_id
                )
            )
            is None
        )
        second = enqueue_source_sync(
            db.get_one(SourceSystem, source_id), db, job_kind="discovery"
        )
        assert second.log_correlation_id and second.log_correlation_id != correlation
