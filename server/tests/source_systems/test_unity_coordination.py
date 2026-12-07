"""Time-based renewal, narrow control reads and durable display convergence on real PostgreSQL."""

import logging
import multiprocessing
from threading import Event
from time import monotonic, sleep
from typing import cast

import pytest
from sqlalchemy import event, select, text
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.audit.scan_activity import scan_session
from app.core.config import JobSettings
from app.source_systems.execution_lease import LeaseLost, fenced_run, maintain_lease
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.source_systems.progress import ScanActivityLog, read_progress, record_activity
from app.source_systems.sync_service import _claim
from app.source_systems.telemetry import measure_scan
from tests.connectors.unity_catalog.test_unity_identity_mysql import provider, scan
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


@pytest.fixture(autouse=True)
def staged(monkeypatch):
    # Every mutation remains inside this fixture's migrated schema; the retained reference is never reset.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_MODE", "verify")
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_MODE", "bulk")


def claimed(world, stopped=lambda: False):
    # Parent ownership uses the same queue/claim service as the production orchestrator.
    db, factory, _, source, _ = world
    run = enqueue_source_sync(source, db)
    db.commit()

    def operational():
        # Scanner attribution applies to operational updates as well as metadata application.
        return scan_session(factory)

    lease = _claim(
        run.id,
        operational,
        JobSettings(unity_discovery_mode="staged", stale_run_seconds=60),
        stopped,
    )
    assert lease.staged
    return run.id, lease, operational


def test_fast_commits_fence_without_per_unit_renewal(world):
    # Increasing safe-unit count cannot increase renewal frequency when the time cadence has not elapsed.
    with provider(world):
        run_id, lease, factory = claimed(world)
        with factory() as db:
            initial = db.execute(
                select(
                    SourceSystemSyncRun.heartbeat_at,
                    SourceSystemSyncRun.lease_expires_at,
                ).where(SourceSystemSyncRun.id == run_id)
            ).one()
        with measure_scan(run_id) as metrics, maintain_lease(lease, factory) as check:
            for _ in range(40):
                check()
                with factory() as db, db.begin():
                    run = fenced_run(db, lease)
                    run.assets_discovered += 1
            assert metrics.coordination["fence_attempts"] == 80
            assert metrics.coordination.get("heartbeat_renewals", 0) == 0
            assert metrics.coordination.get("commit_renewal_scheduled", 0) == 0
            assert metrics.coordination.get("run_reads_full", 0) == 0
        with factory() as db:
            final = db.execute(
                select(
                    SourceSystemSyncRun.heartbeat_at,
                    SourceSystemSyncRun.lease_expires_at,
                    SourceSystemSyncRun.assets_discovered,
                ).where(SourceSystemSyncRun.id == run_id)
            ).one()
        assert tuple(final[:2]) == tuple(initial)
        assert final.assets_discovered == 40


def test_slow_http_remains_leased_on_elapsed_time(world, monkeypatch, caplog):
    # HTTP waits hold no repository transaction while the independent renewal thread keeps healthy work owned.
    monkeypatch.setenv("UNITY_STAGING_HEARTBEAT_SECONDS", "0.15")
    caplog.set_level(logging.INFO, logger="app.source_systems.telemetry")
    delayed = False
    with provider(world) as remote:

        def wait(path):
            # One real provider response is delayed across several renewal periods.
            nonlocal delayed
            if "/tables?" in path and not delayed:
                delayed = True
                sleep(0.7)

        cast(dict[str, object], remote)["before_request"] = wait
        started = monotonic()
        result = scan(world)
        elapsed = monotonic() - started
        assert result.status == "succeeded", result.error_code
        assert delayed
    beats = [
        r.scan_telemetry
        for r in caplog.records
        if hasattr(r, "scan_telemetry") and r.scan_telemetry["role"] == "heartbeat"
    ]
    assert sum(b["coordination"].get("heartbeat_renewals", 0) for b in beats) >= 2
    # Renewal frequency follows elapsed time, so slower runners may legitimately emit more beats.
    assert len(beats) <= int(elapsed / 0.15) + 2


def hold_source(url, source_id, ready, release):
    # An independent process creates genuine database lock contention without carrying any parent's connection pool.
    from tests.source_systems.test_scan_execution_process_mysql import child_factory

    engine, factory = child_factory(url)
    try:
        with factory() as db, db.begin():
            db.scalar(
                select(SourceSystem.id)
                .where(SourceSystem.id == source_id)
                .with_for_update()
            )
            ready.set()
            assert release.wait(10)
    finally:
        engine.dispose()


@pytest.mark.parametrize("expires", [False, True])
def test_renewal_lock_contention_and_expiry_are_fenced(
    world, monkeypatch, expires, caplog
):
    # A healthy owner defers rather than timing out on its application lock; expiry still forbids resurrection.
    caplog.set_level(logging.INFO, logger="app.source_systems.telemetry")
    monkeypatch.setenv("UNITY_STAGING_HEARTBEAT_SECONDS", "0.05")
    with provider(world):
        run_id, lease, ordinary = claimed(world)
        ctx = multiprocessing.get_context("spawn")
        ready, release = ctx.Event(), ctx.Event()
        url = world[1].kw["bind"].url.render_as_string(hide_password=False)
        process = ctx.Process(
            target=hold_source, args=(url, world[3].id, ready, release)
        )
        process.start()
        assert ready.wait(10)
        if expires:
            with ordinary() as db, db.begin():
                db.connection().execute(
                    text(
                        "UPDATE source_system_sync_run SET lease_expires_at=timezone('UTC',clock_timestamp())+interval '200 milliseconds' WHERE id=:id"
                    ),
                    {"id": run_id},
                )

        def factory():
            # The local deadline exercises actual PostgreSQL lock errors rather than mocking the repository.
            db = ordinary()
            db.info["short_heartbeat_lock"] = True
            return db

        def short_lock(session, transaction, connection):
            # Only the heartbeat's owned transaction receives this test budget.
            if session.info.get("short_heartbeat_lock"):
                connection.exec_driver_sql("SET LOCAL lock_timeout='75ms'")

        event.listen(Session, "after_begin", short_lock)
        try:
            with maintain_lease(lease, factory) as check:
                sleep(0.35)
                release.set()
                deadline = monotonic() + 3
                while monotonic() < deadline:
                    if expires and lease.schedule.lost.is_set():
                        break
                    if not expires and monotonic() - lease.schedule.last_renewed < 0.1:
                        break
                    sleep(0.02)
                if expires:
                    assert lease.schedule.lost.is_set()
                    with pytest.raises(LeaseLost):
                        check()
                else:
                    assert not lease.schedule.lost.is_set()
                    check()
        finally:
            release.set()
            process.join(10)
            if process.is_alive():
                process.kill()
                process.join()
            event.remove(Session, "after_begin", short_lock)
        assert process.exitcode == 0
        with ordinary() as db:
            expired = db.scalar(
                text(
                    "SELECT lease_expires_at<=timezone('UTC',clock_timestamp()) FROM source_system_sync_run WHERE id=:id"
                ),
                {"id": run_id},
            )
        assert expired is expires
        beats = [
            r.scan_telemetry
            for r in caplog.records
            if getattr(r, "scan_telemetry", {}).get("role") == "heartbeat"
        ]
        assert (
            sum(b["coordination"].get("heartbeat_deferred_ownership", 0) for b in beats)
            > 0
        )
        assert sum(b["database"].get("lock_timeouts", 0) for b in beats) == 0


def test_database_renewal_failure_stops_owner_before_commit(world, monkeypatch):
    # A real PostgreSQL error in the independent renewal connection fails closed without advancing its cadence.
    monkeypatch.setenv("UNITY_STAGING_HEARTBEAT_SECONDS", "0.05")
    with provider(world):
        _, lease, ordinary = claimed(world)

        def factory():
            # The injected database error is confined to this disposable connection and rolls back normally.
            db = ordinary()
            db.info["fail_heartbeat_database"] = True
            return db

        def fail(session, transaction, connection):
            # Division-by-zero exercises the driver/error/rollback path with a genuine server failure.
            if session.info.get("fail_heartbeat_database"):
                connection.exec_driver_sql("SELECT 1/0")

        event.listen(Session, "after_begin", fail)
        try:
            with maintain_lease(lease, factory) as check:
                assert lease.schedule.lost.wait(3)
                with pytest.raises(LeaseLost):
                    check()
                with pytest.raises(LeaseLost), ordinary() as db, db.begin():
                    fenced_run(db, lease)
        finally:
            event.remove(Session, "after_begin", fail)


def test_coalesced_progress_keeps_atomic_counters_and_terminal_state(
    world, monkeypatch, caplog
):
    # Intermediate display events can lag; every committed counter and the final outcome remain immediately durable.
    monkeypatch.setenv("UNITY_STAGING_PROGRESS_SECONDS", "30")
    caplog.set_level(logging.INFO, logger="app.source_systems.telemetry")
    with provider(world):
        run_id, lease, factory = claimed(world)
        with maintain_lease(lease, factory):
            for index in range(6):
                with factory() as db, db.begin():
                    run = fenced_run(db, lease)
                    persisted = record_activity(
                        run, "saving", "Accepted metadata checkpoint."
                    )
                    assert persisted is (index == 0)
                    run.assets_discovered += 1
            with factory() as db, db.begin():
                run = fenced_run(db, lease, terminal=True)
                run.status = "succeeded"
                assert record_activity(run, "completed", "All required work completed.")
        db, _, admin, source, _ = world
        db.expire_all()
        with measure_scan(run_id) as metrics:
            progress = read_progress(source.id, run_id, db, admin)
        assert progress.assets_discovered == 6
        assert progress.status == "succeeded" and progress.phase == "completed"
        assert len([a for a in progress.activities if a.phase == "saving"]) == 1
        # The nested observer attribution logs its own SQL; source permissions still use the ordinary authorizer.
        assert metrics.coordination.get("run_reads_full", 0) == 0

        observer = next(
            r.scan_telemetry
            for r in reversed(caplog.records)
            if hasattr(r, "scan_telemetry") and r.scan_telemetry["role"] == "observer"
        )
        assert observer["coordination"].get("run_reads_full", 0) == 0
        assert observer["coordination"]["run_reads_narrow"] >= 1


def test_future_display_timestamp_cannot_freeze_progress(world, monkeypatch):
    # Historical process-clock skew is display evidence, never permission to suppress all later updates.
    monkeypatch.setenv("UNITY_STAGING_PROGRESS_SECONDS", "30")
    with provider(world):
        run_id, lease, factory = claimed(world)
        with maintain_lease(lease, factory):
            with factory() as db, db.begin():
                run = fenced_run(db, lease)
                record_activity(run, "saving", "Earlier checkpoint.")
                from datetime import UTC, datetime

                value = ScanActivityLog.model_validate(run.progress_json)
                value.activities[-1].at = datetime(2099, 1, 1, tzinfo=UTC)
                run.progress_json = value.model_dump(mode="json")
            with factory() as db, db.begin():
                run = fenced_run(db, lease)
                assert record_activity(run, "saving", "Current checkpoint.")
                assert (
                    ScanActivityLog.model_validate(run.progress_json)
                    .activities[-1]
                    .at.year
                    != 2099
                )


def test_renewal_acknowledgement_waits_for_outer_commit(world, monkeypatch):
    # A successful SAVEPOINT release followed by outer rollback must neither renew ownership nor postpone retry.
    from app.source_systems.execution_lease import renew_if_due

    monkeypatch.setenv("UNITY_STAGING_HEARTBEAT_SECONDS", "0.05")
    with provider(world):
        run_id, lease, factory = claimed(world)
        with factory() as db, db.begin():
            db.connection().execute(
                text(
                    "UPDATE source_system_sync_run SET heartbeat_at=timezone('UTC',clock_timestamp())-interval '1 second' WHERE id=:id"
                ),
                {"id": run_id},
            )
        lease.schedule.last_renewed = monotonic() - 1
        original = lease.schedule.last_renewed
        with factory() as db:
            fenced_run(db, lease)
            with db.begin_nested():
                renew_if_due(db, lease)
            assert lease.schedule.last_renewed == original
            db.rollback()
            assert "unity_renewal" not in db.info
            assert lease.schedule.last_renewed == original
            with db.begin():
                fenced_run(db, lease)
                renew_if_due(db, lease)
        assert lease.schedule.last_renewed > original


def test_shutdown_racing_renewal_keeps_safe_handoff_available(world, monkeypatch):
    # A stop arriving during heartbeat I/O must not masquerade as lost ownership and prevent durable recovery status.
    from app.source_systems.execution_lease import ScanCancelled

    monkeypatch.setenv("UNITY_STAGING_HEARTBEAT_SECONDS", "0.05")
    stopped, entered = Event(), Event()
    with provider(world):
        run_id, lease, ordinary = claimed(world, stopped.is_set)

        def factory():
            # Only the independent renewal connection signals this bounded race.
            db = ordinary()
            db.info["stop_during_heartbeat"] = True
            return db

        def stop(session, transaction, connection):
            # Real transaction start occurs after the thread's initial stop check.
            if session.info.get("stop_during_heartbeat"):
                stopped.set()
                entered.set()

        event.listen(Session, "after_begin", stop)
        try:
            with maintain_lease(lease, factory) as check:
                assert entered.wait(3)
                sleep(0.05)
                assert not lease.schedule.lost.is_set()
                with pytest.raises(ScanCancelled):
                    check()
                with ordinary() as db, db.begin():
                    run = fenced_run(db, lease, terminal=True, allow_stopped=True)
                    run.status = "queued"
                    record_activity(run, "queued", "Durable work queued for recovery.")
        finally:
            event.remove(Session, "after_begin", stop)
        with ordinary() as db:
            assert db.get_one(SourceSystemSyncRun, run_id).status == "queued"


def test_concurrent_quota_slots_do_not_starve_a_live_catalog(world, monkeypatch):
    # Real processes each keep one ordered request slot rather than racing repeatedly until one HTTP deadline expires.
    from app.unity_catalog.sync.staging_model import StagedDiscovery
    from tests.connectors.unity_catalog.test_unity_identity_mysql import item
    from tests.source_systems.test_unity_concurrency import run_workers

    monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "true")
    monkeypatch.setenv("UNITY_STAGING_PROVIDER_REQUESTS_PER_SECOND", "10")
    monkeypatch.setenv("FIXTURE_HTTP_TIMEOUT", "2")
    with provider(world) as remote:
        remote["catalogs"] = ["main", "secondary", "third"]
        remote["rows"] = [
            item(f"table_{n}", f"{catalog}-{n}", catalog=catalog)
            for catalog in remote["catalogs"]
            for n in range(20)
        ]
        result, _ = run_workers(world, 3)
        assert result.assets_discovered == 189
        state = world[0].get_one(StagedDiscovery, result.id)
        assert state.dispatch["requests"] == len(remote["requests"])
        assert state.comparison["status"] == "verified"


def test_retention_can_target_only_owned_terminal_evidence(world):
    # Retrying a benchmark must not purge older reference evidence to make room for one task-owned failed attempt.
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import func

    from app.unity_catalog.sync.staging_model import StagedDiscovery, StagedObservation
    from app.unity_catalog.sync.staging_store import cleanup_staging

    with provider(world):
        first = scan(world)
        second = scan(world)
        assert first.status == second.status == "succeeded"
    db, factory, _, _, _ = world
    before = db.scalar(
        select(func.count())
        .select_from(StagedObservation)
        .where(StagedObservation.run_id == first.id)
    )
    db.rollback()
    # Each unit drains at most one evidence table; a short table may use less than the limit.
    removed = cleanup_staging(
        factory,
        datetime.now(UTC).replace(tzinfo=None) + timedelta(days=1),
        limit=3,
        run_id=second.id,
    )
    assert 0 < removed <= 3
    db.expire_all()
    assert db.get(StagedDiscovery, first.id) is not None
    assert (
        db.scalar(
            select(func.count())
            .select_from(StagedObservation)
            .where(StagedObservation.run_id == first.id)
        )
        == before
    )
