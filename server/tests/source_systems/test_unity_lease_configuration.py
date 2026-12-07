"""Pinned Unity recovery bounds preserve generic connector ownership and transaction fences."""

from time import monotonic, sleep

import pytest
from pydantic import ValidationError
from sqlalchemy import select, text

from app.audit.scan_activity import scan_session
from app.core.config import JobSettings
from app.source_systems.execution_lease import (
    LeaseLost,
    database_now,
    fenced_run,
    heartbeat_interval,
    maintain_lease,
)
from app.source_systems.jobs import enqueue_source_sync, fail_stale_syncs
from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.sync_service import _claim
from tests.connectors.unity_catalog.test_unity_identity_mysql import provider
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    # Test-owned runs declare their own execution contract, independently of local operator defaults.
    monkeypatch.delenv("SYNC_UNITY_LEASE_SECONDS", raising=False)
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")


@pytest.mark.parametrize("value", [0, 59, 3601])
def test_invalid_unity_lease_is_rejected(value):
    # An unsafe or unbounded recovery setting cannot silently become permissive ownership.
    with pytest.raises(ValidationError):
        JobSettings(unity_lease_seconds=value)


def test_parent_claim_uses_immutable_submitted_unity_lease(world, monkeypatch):
    # Later operator changes cannot extend or shorten an already submitted ownership contract.
    db, factory, _, source, _ = world
    monkeypatch.setenv("SYNC_UNITY_LEASE_SECONDS", "90")
    with provider(world):
        run = enqueue_source_sync(source, db)
        db.commit()
        assert run.performance_settings is not None
        assert run.performance_settings["lease_seconds"] == 90
        cadence = run.performance_settings["effective_heartbeat_seconds"]
        assert isinstance(cadence, (int, float)) and cadence <= 30
        monkeypatch.setenv("SYNC_UNITY_LEASE_SECONDS", "180")
        lease = _claim(
            run.id,
            factory,
            JobSettings(unity_discovery_mode="staged", unity_lease_seconds=180),
        )
        assert lease.staged and lease.seconds == 90
        assert heartbeat_interval(lease) <= 30
        with factory() as session:
            expiry = session.scalar(
                select(SourceSystemSyncRun.lease_expires_at).where(
                    SourceSystemSyncRun.id == run.id
                )
            )
            assert 85 < (expiry - database_now(session)).total_seconds() <= 90


def test_historical_unconfigured_unity_run_keeps_existing_lease(world, monkeypatch):
    # New local tuning must not retroactively shorten the lease of already queued historical work.
    db, factory, _, source, _ = world
    with provider(world):
        run = enqueue_source_sync(source, db)
        db.commit()
        monkeypatch.setenv("SYNC_UNITY_LEASE_SECONDS", "90")
        lease = _claim(
            run.id,
            factory,
            JobSettings(unity_discovery_mode="staged", unity_lease_seconds=90),
        )
        assert lease.seconds == 900


def test_smaller_connector_ignores_unity_lease(world, monkeypatch):
    # Smaller connectors retain their existing generic ownership and stale-worker semantics.
    db, factory, _, source, _ = world
    monkeypatch.setenv("SYNC_UNITY_LEASE_SECONDS", "90")
    run = enqueue_source_sync(source, db)
    db.commit()
    lease = _claim(
        run.id, factory, JobSettings(stale_run_seconds=120, unity_lease_seconds=90)
    )
    assert not lease.staged and lease.seconds == 120


def test_expired_short_lease_cannot_renew_or_commit_after_recovery(world, monkeypatch):
    # Recovery replaces ownership only after database-time expiry; old attempts cannot resurrect it.
    db, factory, _, source, _ = world
    monkeypatch.setenv("SYNC_UNITY_LEASE_SECONDS", "60")
    with provider(world):
        run = enqueue_source_sync(source, db)
        db.commit()
        lease = _claim(run.id, factory, JobSettings(unity_discovery_mode="staged"))
        with factory() as session, session.begin():
            session.execute(
                text(
                    "UPDATE source_system_sync_run SET lease_expires_at = timezone('UTC', clock_timestamp()) - interval '1 second' WHERE id=:id"
                ),
                {"id": run.id},
            )
        assert (
            fail_stale_syncs(
                JobSettings(unity_discovery_mode="staged"), session_factory=factory
            )
            == 1
        )
        replacement = _claim(
            run.id, factory, JobSettings(unity_discovery_mode="staged")
        )
        assert replacement.seconds == 60 and replacement.token != lease.token
        with factory() as session, pytest.raises(LeaseLost):
            fenced_run(session, lease)
        with factory() as session, session.begin():
            current = fenced_run(session, replacement)
            current.assets_discovered += 1
        with factory() as session:
            assert session.get_one(SourceSystemSyncRun, run.id).assets_discovered == 1


def test_healthy_work_outlives_short_lease(world, monkeypatch):
    # A real elapsed lease period must not abandon healthy I/O while independent renewals retain ownership.
    db, factory, _, source, _ = world
    monkeypatch.setenv("SYNC_UNITY_LEASE_SECONDS", "60")
    monkeypatch.setenv("UNITY_STAGING_HEARTBEAT_SECONDS", "10")
    with provider(world):
        run = enqueue_source_sync(source, db)
        db.commit()

        def operational():
            # Observation and renewal use the normal scanner attribution context.
            return scan_session(factory)

        lease = _claim(run.id, operational, JobSettings(unity_discovery_mode="staged"))
        assert lease.staged and lease.seconds == 60
        with factory() as session:
            initial = session.get_one(SourceSystemSyncRun, run.id).lease_expires_at
        with maintain_lease(lease, operational) as check:
            deadline = monotonic() + 62
            while monotonic() < deadline:
                # Simulate remote waiting without retaining a Session, connection or ownership lock.
                sleep(0.5)
                check()
            with operational() as session, session.begin():
                current = fenced_run(session, lease)
                assert initial is not None and current.lease_expires_at is not None
                assert current.lease_expires_at > initial
                assert current.lease_expires_at > database_now(session)


def test_scheduler_and_manual_submit_pin_one_execution_environment(world, monkeypatch):
    # A real due occurrence must pin the same operator contract as an ordinary submitted scan.
    from datetime import timedelta

    from app.source_systems import scheduler
    from app.source_systems.model import SourceSystemSyncSchedule

    db, factory, _, source, _ = world
    monkeypatch.setenv("SYNC_UNITY_LEASE_SECONDS", "90")
    monkeypatch.setenv("UNITY_STAGING_PROVIDER_REQUESTS_PER_SECOND", "25")
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_BATCH_SIZE", "500")
    monkeypatch.setattr(scheduler, "SessionLocal", factory)
    with provider(world):
        manual = enqueue_source_sync(source, db)
        now = database_now(db)
        db.add(
            SourceSystemSyncSchedule(
                source_system_id=source.id,
                is_enabled=True,
                interval_minutes=1440,
                next_run_at=now - timedelta(seconds=1),
            )
        )
        db.commit()
        assert scheduler.schedule_due_syncs(now=now) == 1
        with factory() as session:
            scheduled = session.scalars(
                select(SourceSystemSyncRun).where(
                    SourceSystemSyncRun.source_system_id == source.id,
                    SourceSystemSyncRun.trigger_type == "scheduled",
                )
            ).one()
            assert manual.performance_settings is not None
            assert scheduled.performance_settings is not None
            for field, value in {
                "lease_seconds": 90,
                "request_rate": 25,
                "application_batch_size": 500,
            }.items():
                assert manual.performance_settings[field] == value
                assert scheduled.performance_settings[field] == value
