"""Real worker crash recovery owns its queue through an isolated PostgreSQL schema.

Keep this process-wide queue test separate from request/service tests that intentionally
retain queued jobs: a one-shot worker must claim this test's job, not earlier fixture work.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.external_applications import scan_service as scans
from app.external_applications.scan_model import ApplicationCatalogScanRequest
from tests.external_applications.test_application_catalog_scans_mysql import (
    scan_world as scan_world,
)
from tests.external_applications.test_application_catalog_scans_mysql import selection
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


def test_actual_application_worker_kill_retains_receipt_and_fences_recovery(
    scan_world, tmp_path
):
    # A killed standard worker leaves a recoverable durable job; its consumed key can never enqueue replacement work.
    import os
    import subprocess
    import sys
    from threading import Event

    from app.core.config import JobSettings
    from app.source_systems.execution_lease import LeaseLost, RunLease, require_lease
    from app.source_systems.jobs import fail_stale_syncs
    from app.source_systems.model import SourceSystemSyncRun

    world, state, _, _, _, actor = scan_world
    db, factory, _, _, _ = world
    # The real worker consumes the oldest queued job across this entire database.
    assert (
        db.scalar(
            select(func.count())
            .select_from(SourceSystemSyncRun)
            .where(SourceSystemSyncRun.status == "queued")
        )
        == 0
    ), "Crash-recovery fixture must own an empty queue before submitting its job"
    selected = selection(scan_world)
    job, _ = scans.submit(db, actor, selected, "killed-worker")
    receipt = db.scalar(
        select(ApplicationCatalogScanRequest).where(
            ApplicationCatalogScanRequest.public_id == str(job.id)
        )
    )
    assert receipt is not None and receipt.run_id is not None
    run_id = receipt.run_id
    entered, release = Event(), Event()

    def block_tables(path):
        # The disposable HTTP provider holds enumeration while the real CLI worker owns its durable lease.
        if "/tables?" in path:
            entered.set()
            release.wait(timeout=30)

    state["before_request"] = block_tables
    isolated_database = db.get_bind().url.database
    assert isolated_database and isolated_database.endswith("_test")
    db.rollback()
    with (tmp_path / "killed-worker.log").open("w") as output:
        process = subprocess.Popen(
            [sys.executable, "-m", "scripts.sync_worker", "--once"],
            env={**os.environ, "DB_NAME": isolated_database},
            stdout=output,
            stderr=subprocess.STDOUT,
        )
        try:
            assert entered.wait(timeout=20)
            run = db.get_one(SourceSystemSyncRun, run_id)
            assert run.status == "running" and run.lease_token
            old_lease = RunLease(
                run.id,
                run.source_system_id,
                run.execution_generation,
                run.lease_token,
                30,
                lambda: False,
            )
            db.rollback()
            process.kill()
            process.wait(timeout=10)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)
            release.set()
            state.pop("before_request", None)
    # Advance only this isolated lease's expiry, avoiding a long real-time recovery delay.
    run = db.get_one(SourceSystemSyncRun, run_id)
    run.lease_expires_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=1)
    db.commit()
    assert fail_stale_syncs(JobSettings(), session_factory=factory) == 1
    db.expire_all()
    terminal = scans.read_job(db, actor, str(job.id))
    assert terminal.status == "failed" and terminal.metadata.outcome == "failed"
    assert not terminal.readiness.ready_for_publication_validation
    replay, active = scans.submit(db, actor, selected, "killed-worker")
    assert replay.id == job.id and not active
    with factory() as fenced:
        with pytest.raises(LeaseLost):
            require_lease(fenced, old_lease)
