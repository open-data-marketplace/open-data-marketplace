"""Real PostgreSQL proofs for queue acceptance, FIFO and request replay."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.assets.service import _utcnow
from app.core.config import JobSettings
from app.core.database.session import SessionLocal
from app.source_systems.jobs import earlier_source_request, enqueue_source_sync
from app.source_systems.model import (
    SourceSystem,
    SourceSystemSyncRun,
    SourceSystemSyncSchedule,
)
from app.source_systems.scheduler import schedule_due_syncs
from app.source_systems.sync_service import _claim
from tests.source_systems.test_sync_jobs_mysql import source_id as source_id

# Queue requests commit across sessions, so their ownership records need a disposable catalogue.
pytestmark = pytest.mark.usefixtures("committed_catalogue")


def request(source_id, key, **kwargs):
    # Use independent committed sessions to exercise the real Source mutex and uniqueness contract.
    with SessionLocal() as db, db.begin():
        run = enqueue_source_sync(
            db.get_one(SourceSystem, source_id), db, request_key=key, **kwargs
        )
        return run.id


def test_distinct_requests_wait_and_retries_reuse_identity(source_id):
    # The second request is durable rather than rejected, but cannot pass its active predecessor.
    first = request(source_id, "first")
    second = request(source_id, "second", requested_scope={"schemas": ["one_table"]})
    assert (
        request(source_id, "second", requested_scope={"schemas": ["one_table"]})
        == second
    )
    with pytest.raises(HTTPException, match="different scan request"):
        request(source_id, "second", requested_scope={"schemas": ["other"]})
    with SessionLocal() as db:
        assert db.scalar(
            select(earlier_source_request()).where(SourceSystemSyncRun.id == second)
        )
        assert "waiting for Source scan" in str(
            db.get_one(SourceSystemSyncRun, second).progress_json
        )
    with pytest.raises(HTTPException, match="earlier Source scan"):
        _claim(second, SessionLocal, JobSettings(stale_run_seconds=60))
    lease = _claim(first, SessionLocal, JobSettings(stale_run_seconds=60))
    assert lease.run_id == first
    with SessionLocal() as db, db.begin():
        # An interrupted test-owned execution is terminal before its successor can claim.
        run = db.get_one(SourceSystemSyncRun, first)
        run.status = "cancelled"
        run.lease_token = run.lease_expires_at = None
    assert (
        _claim(second, SessionLocal, JobSettings(stale_run_seconds=60)).run_id == second
    )


def test_concurrent_identical_submission_is_one_request(source_id):
    # Lost acknowledgements and racing clients must resolve to the same durable queue identity.
    with ThreadPoolExecutor(max_workers=3) as pool:
        ids = list(pool.map(lambda _: request(source_id, "same"), range(3)))
    assert len(set(ids)) == 1


def test_due_daily_job_queues_behind_manual_request(source_id):
    # Simulate a due 1,440-minute occurrence without waiting a day or changing wall clocks.
    first = request(source_id, "manual")
    now = _utcnow()
    with SessionLocal() as db, db.begin():
        db.add(
            SourceSystemSyncSchedule(
                source_system_id=source_id,
                is_enabled=True,
                interval_minutes=1440,
                next_run_at=now - timedelta(seconds=1),
            )
        )
    assert schedule_due_syncs(now=now) == 1
    assert schedule_due_syncs(now=now) == 0
    with SessionLocal() as db:
        runs = list(
            db.scalars(
                select(SourceSystemSyncRun)
                .where(SourceSystemSyncRun.source_system_id == source_id)
                .order_by(SourceSystemSyncRun.id)
            )
        )
        assert len(runs) == 2
        assert runs[0].id == first and runs[1].trigger_type == "scheduled"
        assert runs[1].status == "queued" and runs[1].started_at is None


def test_cancel_pending_does_not_revoke_running_owner(source_id):
    # Cancelling a queued request must leave the current execution generation and lease valid.
    from app.source_systems.progress import cancel_scan
    from app.users.model import User

    first = request(source_id, "first")
    second = request(source_id, "second")
    _claim(first, SessionLocal, JobSettings(stale_run_seconds=60))
    with SessionLocal() as db, db.begin():
        user = User(username="queue-cancel", password="unused", email="", role="admin")
        db.add(user)
        db.flush()
        identifier = user.id
    try:
        with SessionLocal() as db:
            generation = db.get_one(SourceSystem, source_id).execution_generation
            cancel_scan(source_id, second, db, db.get_one(User, identifier))
        with SessionLocal() as db:
            assert (
                db.get_one(SourceSystem, source_id).execution_generation == generation
            )
            assert db.get_one(SourceSystemSyncRun, first).status == "running"
            assert db.get_one(SourceSystemSyncRun, second).status == "cancelled"
    finally:
        with SessionLocal() as db, db.begin():
            db.delete(db.get_one(User, identifier))


def test_queued_request_rechecks_disabled_requester(source_id):
    # Authority is checked again after waiting; stale submission permission cannot start execution.
    from app.users.model import User

    with SessionLocal() as db, db.begin():
        user = User(username="queue-revoked", password="unused", email="", role="admin")
        db.add(user)
        db.flush()
        identifier = user.id
    run_id = request(source_id, "revoked", requested_by_id=identifier)
    with SessionLocal() as db, db.begin():
        db.get_one(User, identifier).is_disabled = True
    with pytest.raises(HTTPException, match="no longer has"):
        _claim(run_id, SessionLocal)
    with SessionLocal() as db:
        run = db.get_one(SourceSystemSyncRun, run_id)
        assert run.status == "failed" and run.error_code == "request_authority_revoked"
        assert run.started_at is None


def test_submission_rollback_does_not_reserve_request_key(source_id):
    # A failed acceptance transaction cannot leave an invisible reservation that poisons client retry.
    with SessionLocal() as db:
        enqueue_source_sync(
            db.get_one(SourceSystem, source_id), db, request_key="rolled-back"
        )
        db.rollback()
    identifier = request(source_id, "rolled-back")
    assert request(source_id, "rolled-back") == identifier


def test_source_detail_separates_latest_history_from_active_head(source_id):
    # A cancelled newer request must never make the Source appear idle while its predecessor is active.
    from app.source_systems.service import read_source_system_detail

    first = request(source_id, "older")
    second = request(source_id, "cancelled-newest")
    with SessionLocal() as db, db.begin():
        db.get_one(SourceSystemSyncRun, second).status = "cancelled"
    with SessionLocal() as db:
        detail = read_source_system_detail(source_id, db)
        assert detail.latest_sync_run and detail.latest_sync_run.id == second
        assert detail.active_sync_run and detail.active_sync_run.id == first


def test_demoted_owner_keeps_saved_scan_but_loses_scope_override(source_id):
    # Losing administrator privileges must invalidate a queued override, even when Source ownership survives.
    from uuid import uuid4

    from app.application_domains.model import ApplicationDomain
    from app.users.model import User

    with SessionLocal() as db, db.begin():
        user = User(
            username="queue-owner-" + uuid4().hex,
            password="unused",
            email="",
            role="admin",
        )
        db.add(user)
        db.flush()
        owner = user.id
        domain = ApplicationDomain(
            name="Queue ownership",
            description="Isolated authority test",
            application_domain_owner_id=owner,
        )
        db.add(domain)
        db.flush()
        db.get_one(SourceSystem, source_id).application_domain_id = domain.id
    overridden = request(
        source_id,
        "administrator-scope",
        requested_by_id=owner,
        requested_scope={"databases": ["one"]},
    )
    with SessionLocal() as db, db.begin():
        db.get_one(User, owner).role = "guest"
    with pytest.raises(HTTPException, match="no longer has"):
        _claim(overridden, SessionLocal)
    configured = request(source_id, "saved-scope", requested_by_id=owner)
    assert _claim(configured, SessionLocal).run_id == configured
