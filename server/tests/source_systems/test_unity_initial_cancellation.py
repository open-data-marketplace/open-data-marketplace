"""Measured cancellation during a genuinely half-applied expensive initial column population."""

import json
import os
import time
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.audit.model import AuditRecord
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.progress import cancel_scan
from app.source_systems.scan_model import DiscoveredContainer
from tests.connectors.unity_catalog.test_unity_identity_mysql import assets, provider
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_concurrency import workers
from tests.source_systems.test_unity_discovery_quanta import (
    release_fixture_work as release_fixture_work,
)


@pytest.mark.skipif(
    os.environ.get("RUN_UNITY_INITIAL_CANCEL") != "1",
    reason="explicit measured wide-table process scenario",
)
def test_wide_initial_cancel_latency_and_same_identity_recovery(
    world, monkeypatch, tmp_path
):
    # The protected benchmark is never touched; three real processes share this fixture-owned queue and provider.
    for key, value in {
        "SYNC_UNITY_DISCOVERY_MODE": "staged",
        "UNITY_STAGING_COMPARISON_MODE": "verify",
        "UNITY_STAGING_APPLICATION_MODE": "bulk",
        "UNITY_STAGING_CONCURRENT_CATALOGS": "true",
        "UNITY_STAGING_APPLICATION_BATCH_SIZE": "500",
        "UNITY_STAGING_APPLICATION_CREATION_COST": "2000",
        "UNITY_STAGING_ENUMERATION_REPLAY_COUNT": "100",
        "UNITY_STAGING_DISCOVERY_CONTENTION_RETRY_SECONDS": "0.1",
    }.items():
        monkeypatch.setenv(key, value)
    from tests.source_systems import test_unity_concurrency as process_fixture

    # The shared helper's 500 fast idle ticks cover small fixtures; this expensive case keeps the same90s outer deadline.
    monkeypatch.setattr(
        process_fixture,
        "WORKER",
        process_fixture.WORKER.replace("range(500)", "range(5000)"),
    )
    db, factory, admin, source, _ = world
    processes = []
    with provider(world) as remote:
        remote["rows"][0]["columns"] = [
            dict(
                name=f"c{i:04}",
                column_id=str(i),
                type_name="DECIMAL",
                type_text="decimal(18,2)",
                type_precision=18,
                type_scale=2,
                nullable=i % 2 == 0,
                position=i,
                comment="Expensive source description " + "x" * 2048,
            )
            for i in range(3200)
        ]
        run = enqueue_source_sync(source, db)
        db.commit()
        try:
            processes = workers(world, run.id, 3)
            deadline = time.monotonic() + 90
            while True:
                # Narrow committed counters establish real application progress; discovery time is not used as a percentage.
                db.rollback()
                created = db.scalar(
                    select(SourceSystemSyncRun.assets_created).where(
                        SourceSystemSyncRun.id == run.id
                    )
                )
                if created >= 1400:
                    break
                assert time.monotonic() < deadline
                assert all(p.poll() is None for p in processes)
                time.sleep(0.01)
            assert created < 2800
            started = time.monotonic()
            cancelled = cancel_scan(source.id, run.id, db, admin)
            cancel_seconds = time.monotonic() - started
            assert cancelled.status == "cancelled"
            assert cancel_seconds <= 5
            stop_started = time.monotonic()
            for process in processes:
                assert process.wait(15) == 0, (
                    process.stderr.read().decode() if process.stderr else ""
                )
            stop_seconds = time.monotonic() - stop_started
            db.expire_all()
            partial = {a.external_id: a.id for a in assets(world)}
            assert 1400 <= len(partial) < 2800
            table = next(a for a in assets(world) if a.name == "first")
            inventory = db.scalar(
                select(DiscoveredContainer).where(
                    DiscoveredContainer.source_system_id == source.id,
                    DiscoveredContainer.imported_asset_id == table.id,
                )
            )
            assert inventory is not None and not inventory.enumeration_complete
            assert all(a.status != "missing" for a in assets(world))
            # A real stewardship edit after interruption must survive a fresh accepted generation.
            edited = next(a for a in assets(world) if a.name == "c0000")
            edited.description = "Steward retained through recovery"
            db.commit()
            audit = db.scalar(select(func.count()).select_from(AuditRecord))
            recovered = enqueue_source_sync(source, db)
            db.commit()
            processes = workers(world, recovered.id, 3)
            for process in processes:
                assert process.wait(90) == 0, (
                    process.stderr.read().decode() if process.stderr else ""
                )
            db.expire_all()
            assert db.get_one(SourceSystemSyncRun, recovered.id).status == "succeeded"
            complete = {a.external_id: a.id for a in assets(world)}
            assert partial.items() <= complete.items()
            assert len(complete) == 3200 + 2 + 2 + 6
            assert db.scalar(select(func.count()).select_from(AuditRecord)) == audit
            db.refresh(edited)
            assert edited.description == "Steward retained through recovery"
            output = Path(os.environ.get("UNITY_INITIAL_CANCEL_OUTPUT", str(tmp_path)))
            output.mkdir(parents=True, exist_ok=True)
            (output / "result.json").write_text(
                json.dumps(
                    dict(
                        passed=True,
                        created_before_cancel=created,
                        cancel_seconds=cancel_seconds,
                        worker_stop_seconds=stop_seconds,
                        partial_assets=len(partial),
                        complete_assets=len(complete),
                        identities_preserved=True,
                        partial_population_incomplete=True,
                        steward_edit_preserved=True,
                        audit_growth_during_recovery=0,
                    ),
                    indent=2,
                )
            )
        finally:
            # Only these owned worker processes can be terminated by fixture cleanup.
            for process in processes:
                if process.poll() is None:
                    process.kill()
                process.wait()
