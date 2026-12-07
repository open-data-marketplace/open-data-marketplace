"""Real processes, PostgreSQL ownership and HTTP discovery over disposable fixtures."""

import json
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from threading import Event
from typing import cast
from unittest.mock import patch

import pytest
from sqlalchemy import func, select, text

from app.audit.model import AuditRecord
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.model import SourceSystemSyncRun
from app.unity_catalog.sync.staging_model import (
    StagedCatalogWork,
    StagedDiscovery,
    StagedObservation,
)
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    item,
)
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    provider as fixture_provider,
)
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_scan_benchmark_mysql import inventory


@contextmanager
def provider(world):
    # This disposable OSS server owns its namespace; child processes must trust its actual assigned port.
    from app.source_systems.model import SourceSystemConnection

    with fixture_provider(world) as state:
        db, _factory, _admin, source, _domains = world
        port = db.scalar(
            select(SourceSystemConnection.port).where(
                SourceSystemConnection.source_system_id == source.id
            )
        )
        assert port is not None
        with patch.dict(
            os.environ, {"UNITY_CATALOG_HTTP_AUTHORITATIVE_OSS_PORT": str(port)}
        ):
            yield state


WORKER = """
import sys,time,os
from app.core.database import model_registry
from sqlalchemy import select
from app.core.database.session import SessionLocal
from app.core.config import JobSettings
from app.source_systems.jobs import process_next_sync
from app.source_systems.model import SourceSystemSyncRun
for _ in range(500):
    process_next_sync(settings=JobSettings(unity_discovery_mode='staged',stale_run_seconds=60,connection_timeout_seconds=int(os.environ.get('FIXTURE_HTTP_TIMEOUT','10'))))
    with SessionLocal() as db:
        status=db.scalar(select(SourceSystemSyncRun.status).where(SourceSystemSyncRun.id==int(sys.argv[1])))
    if status not in ('queued','running'):break
    time.sleep(.01)
else:raise SystemExit('Work did not finish')
"""


def workers(world, run_id, count):
    # New interpreters use only this fixture's schema; no inherited pool or monkeypatched claim can hide a race.
    db = world[0]
    schema = db.scalar(text("SELECT current_schema()"))
    assert schema.startswith("marketplace_fixture_")
    db.rollback()
    env = dict(
        os.environ,
        PGOPTIONS=f"-csearch_path={schema} -ctimezone=UTC",
        UNITY_STAGING_CONCURRENT_CATALOGS="true",
        UNITY_STAGING_COMPARISON_MODE="verify",
        UNITY_STAGING_APPLICATION_MODE="bulk",
    )
    return [
        subprocess.Popen(
            [sys.executable, "-c", WORKER, str(run_id)],
            cwd=Path(__file__).resolve().parents[2],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        for _ in range(count)
    ]


def run_workers(world, count, release_requests: Event | None = None):
    # Public parent identity is retained through all child quanta and finalization.
    db, _, _, source, _ = world
    run = enqueue_source_sync(source, db)
    db.commit()
    processes = workers(world, run.id, count)
    peak = 0
    try:
        deadline = time.monotonic() + 90
        while any(p.poll() is None for p in processes):
            assert time.monotonic() < deadline
            db.rollback()
            active = db.scalar(
                select(func.count())
                .select_from(StagedCatalogWork)
                .where(StagedCatalogWork.status == "running")
            )
            peak = max(peak, active)
            assert active <= count
            # Hold provider replies until the observer has witnessed the intended parallel claims.
            if release_requests is not None and active == count:
                release_requests.set()
            time.sleep(0.02)
        for p in processes:
            assert p.returncode == 0, p.stderr.read().decode() if p.stderr else ""
    finally:
        if release_requests is not None:
            release_requests.set()
        for p in processes:
            if p.poll() is None:
                p.kill()
            p.wait()
    db.expire_all()
    result = db.get_one(SourceSystemSyncRun, run.id)
    assert result.status == "succeeded", (result.error_code, result.error_message)
    return result, peak


def test_concurrency_one_and_three_have_exact_domain_equivalence(world, monkeypatch):
    # Repeat the same provider identities through real competing workers; only elapsed scheduling may differ.
    db = world[0]
    monkeypatch.setenv("UNITY_STAGING_DISCOVERY_GLOBAL_LIMIT", "1")
    monkeypatch.setenv("UNITY_STAGING_DISCOVERY_SOURCE_LIMIT", "1")
    monkeypatch.setenv("UNITY_STAGING_DISCOVERY_RUN_LIMIT", "1")
    with provider(world) as state:
        state["catalogs"] = ["main", "secondary", "third"]
        state["rows"].extend(
            [
                item("other", "D", catalog="secondary"),
                item("last", "E", catalog="third"),
            ]
        )
        first, _ = run_workers(world, 1)
        identifiers = {a.external_id: a.id for a in assets(world)}
        baseline = inventory(world)
        serial_requests = len(state["requests"])
        state["requests"].clear()
        audit = db.scalar(select(func.count()).select_from(AuditRecord))
        for key in ("GLOBAL", "SOURCE", "RUN"):
            monkeypatch.setenv(f"UNITY_STAGING_DISCOVERY_{key}_LIMIT", "3")
        # A fixed HTTP delay can miss parallelism on a busy runner; observe all claims before releasing I/O.
        release_requests = Event()

        def hold_catalog_requests(path: str) -> None:
            if "/schemas?" in path and "page_token=" not in path:
                assert release_requests.wait(timeout=8), (
                    "Parallel catalog claims were not observed"
                )

        cast(dict[str, object], state)["before_request"] = hold_catalog_requests
        second, peak = run_workers(world, 3, release_requests)
        assert peak == 3
        assert len(state["requests"]) == serial_requests
        assert identifiers == {a.external_id: a.id for a in assets(world)}
        assert baseline == inventory(world)
        assert db.scalar(select(func.count()).select_from(AuditRecord)) == audit
        stage = db.get_one(StagedDiscovery, second.id)
        assert stage.finalization["required_complete"]
        assert (
            db.scalar(
                select(func.count())
                .select_from(StagedCatalogWork)
                .where(
                    StagedCatalogWork.run_id == second.id,
                    StagedCatalogWork.status != "complete",
                )
            )
            == 0
        )
        assert second.assets_created == second.assets_updated == 0
        assert second.assets_unchanged == len(identifiers)
        assert db.scalar(
            select(func.count())
            .select_from(StagedObservation)
            .where(StagedObservation.run_id == second.id)
        ) == len(identifiers)


def test_cancel_revokes_delayed_child_commits(world, monkeypatch):
    # Cancellation while a real process is inside provider I/O prevents its delayed response from becoming evidence.
    from threading import Event

    from app.source_systems.progress import cancel_scan
    from app.source_systems.sync_service import run_source_system_sync

    monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "true")
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    db, factory, admin, source, _ = world
    held, release = Event(), Event()
    with provider(world) as state:
        run = enqueue_source_sync(source, db)
        db.commit()
        # Two root pages are pinned before catalog work is released.
        for _ in range(3):
            run_source_system_sync(run.id, session_factory=factory)

        def pause(path):
            if "/schemas?" in path:
                held.set()
                release.wait(20)

        cast(dict[str, object], state)["before_request"] = pause
        processes = workers(world, run.id, 3)
        try:
            assert held.wait(15)
            db.rollback()
            before = db.scalar(
                select(func.count())
                .select_from(StagedObservation)
                .where(StagedObservation.run_id == run.id)
            )
            result = cancel_scan(source.id, run.id, db, admin)
            assert result.status == "cancelled"
            release.set()
            for p in processes:
                assert p.wait(timeout=15) == 0, (
                    p.stderr.read().decode() if p.stderr else ""
                )
            db.expire_all()
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(StagedObservation)
                    .where(StagedObservation.run_id == run.id)
                )
                == before
            )
            assert not assets(world)
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(StagedCatalogWork)
                    .where(
                        StagedCatalogWork.run_id == run.id,
                        StagedCatalogWork.status.in_(("running", "queued")),
                    )
                )
                == 0
            )
        finally:
            release.set()
            for p in processes:
                if p.poll() is None:
                    p.kill()
                p.wait()


@pytest.mark.parametrize("boundary", ["staging", "application", "finalization"])
def test_process_crash_resumes_atomic_receipts(world, monkeypatch, boundary, tmp_path):
    # os._exit after a real committed safe unit bypasses cleanup and forces durable lease recovery.
    from datetime import timedelta

    from app.core.config import JobSettings
    from app.source_systems.execution_lease import database_now
    from app.source_systems.jobs import fail_stale_syncs

    monkeypatch.setenv("UNITY_STAGING_DISCOVERY_GLOBAL_LIMIT", "3")
    monkeypatch.setenv("UNITY_STAGING_FINALIZATION_BATCH_SIZE", "1")
    marker = tmp_path / "crash"
    injection = """
from pathlib import Path
marker=Path(sys.argv[2])
def inject(original):
    def crash(*args,**kwargs):
        value=original(*args,**kwargs)
        if os.environ.get('CRASH_CHILD_ONLY')=='1' and args[1].operation=='catalogs':return value
        marker.write_text('committed')
        os._exit(72)
    return crash
"""
    if boundary == "staging":
        injection += "from app.unity_catalog.sync.staging_store import StagingStore\nStagingStore.commit_page=inject(StagingStore.commit_page)\n"
    elif boundary == "application":
        injection += "from app.source_systems import sync_service\nsync_service._batch=inject(sync_service._batch)\n"
    else:
        injection += "from app.unity_catalog.sync import finalization as unity_finalization\nunity_finalization.coverage_unit=inject(unity_finalization.coverage_unit)\n"
    code = WORKER.replace("import sys,time", "import sys,time,os").replace(
        "for _ in range(500):", injection + "\nfor _ in range(500):"
    )
    db, factory, _, source, _ = world
    with provider(world):
        run = enqueue_source_sync(source, db)
        db.commit()
        schema = db.scalar(text("SELECT current_schema()"))
        db.rollback()
        env = dict(
            os.environ,
            PGOPTIONS=f"-csearch_path={schema}",
            SYNC_UNITY_DISCOVERY_MODE="staged",
            UNITY_STAGING_CONCURRENT_CATALOGS="true",
            UNITY_STAGING_COMPARISON_MODE="verify",
            UNITY_STAGING_APPLICATION_MODE="bulk",
            CRASH_CHILD_ONLY="1" if boundary == "staging" else "0",
        )
        process = subprocess.Popen(
            [sys.executable, "-c", code, str(run.id), str(marker)],
            env=env,
            cwd=Path(__file__).resolve().parents[2],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        try:
            assert process.wait(timeout=30) == 72, (
                process.stderr.read().decode() if process.stderr else ""
            )
            assert marker.exists()
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
        with factory() as session, session.begin():
            now = database_now(session) - timedelta(seconds=120)
            parent = session.get_one(SourceSystemSyncRun, run.id)
            parent.lease_expires_at = now
            for child in session.scalars(
                select(StagedCatalogWork).where(
                    StagedCatalogWork.run_id == run.id,
                    StagedCatalogWork.status == "running",
                )
            ):
                child.lease_expires_at = now
        fail_stale_syncs(JobSettings(stale_run_seconds=60), session_factory=factory)
        processes = workers(world, run.id, 3)
        for p in processes:
            assert p.wait(timeout=40) == 0, p.stderr.read().decode() if p.stderr else ""
        db.expire_all()
        final = db.get_one(SourceSystemSyncRun, run.id)
        assert final.status == "succeeded", (final.error_code, final.error_message)
        assert final.assets_created == len(assets(world)) == 12
        assert len({a.external_id for a in assets(world)}) == 12
        assert db.get_one(StagedDiscovery, run.id).finalization["required_complete"]


def test_failed_child_and_cross_stream_identity_conflict_are_conservative(world):
    # A conflicting provider ID in sibling catalogs remains visible to the one parent-wide identity barrier.
    db = world[0]
    with provider(world) as state:
        state["rows"].append(item("duplicate", "A", catalog="secondary"))
        # Conflict warnings legitimately make the parent partial; bypass success-only helper assertion.
        run = enqueue_source_sync(world[3], db)
        db.commit()
        processes = workers(world, run.id, 3)
        for p in processes:
            assert p.wait(timeout=30) == 0, p.stderr.read().decode() if p.stderr else ""
        db.expire_all()
        final = db.get_one(SourceSystemSyncRun, run.id)
        assert final.status == "partially_succeeded"
        assert final.assets_marked_missing == 0
        assert not any(a.name in {"first", "duplicate"} for a in assets(world))


@pytest.mark.parametrize(
    "fault", ["rate_limit", "expired", "cycle", "empty_page", "forbidden"]
)
def test_http_faults_preserve_epoch_and_scope_authority(world, fault):
    # The actual HTTP client handles fault responses while competing processes share durable checkpoints.
    from threading import Lock
    from urllib.parse import parse_qs, urlsplit

    db = world[0]
    lock = Lock()
    injected = False
    times = []
    with provider(world) as state:
        state["rows"].append(item("other", "D", catalog="secondary"))

        def respond(handler):
            nonlocal injected
            query = parse_qs(urlsplit(handler.path).query)
            if "/schemas?" not in handler.path:
                return False
            with lock:
                times.append(time.monotonic())
                if injected:
                    return False
                if fault in {"expired", "cycle"} and "page_token" not in query:
                    return False
                injected = True
            if fault == "rate_limit":
                handler.send_response(429)
                handler.send_header("Retry-After", ".4")
                handler.end_headers()
            elif fault == "expired":
                handler.send_error(410)
            elif fault == "forbidden":
                handler.send_error(403)
            else:
                handler.send_response(200)
                handler.end_headers()
                handler.wfile.write(
                    json.dumps(
                        {
                            "schemas": [],
                            "next_page_token": query.get("page_token", ["0"])[0]
                            if fault == "cycle"
                            else "0",
                        }
                    ).encode()
                )
            return True

        cast(dict[str, object], state)["respond"] = respond
        run = enqueue_source_sync(world[3], db)
        db.commit()
        processes = workers(world, run.id, 3)
        for p in processes:
            assert p.wait(timeout=40) == 0, p.stderr.read().decode() if p.stderr else ""
        db.expire_all()
        final = db.get_one(SourceSystemSyncRun, run.id)
        assert injected
        if fault in {"rate_limit", "expired", "empty_page"}:
            assert final.status == "succeeded", (final.error_code, final.error_message)
            assert len(assets(world)) == 15
        else:
            assert final.status == "partially_succeeded"
        assert final.assets_marked_missing == 0
        stage = db.get_one(StagedDiscovery, run.id)
        if fault == "expired":
            assert stage.epoch == 2
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(StagedCatalogWork)
                    .where(
                        StagedCatalogWork.run_id == run.id,
                        StagedCatalogWork.epoch == 1,
                        StagedCatalogWork.status == "revoked",
                    )
                )
                > 0
            )
        if fault == "rate_limit":
            assert times[1] - times[0] >= 0.3


def test_huge_catalog_yields_before_small_catalog_finishes(world, monkeypatch):
    # One discovery slot forces fairness to come from durable page quanta, not extra capacity.
    from urllib.parse import parse_qs, urlsplit

    for key in ("GLOBAL", "SOURCE", "RUN"):
        monkeypatch.setenv(f"UNITY_STAGING_DISCOVERY_{key}_LIMIT", "1")
    with provider(world) as state:
        state["rows"].extend(item("large" + str(i), "L" + str(i)) for i in range(20))
        state["rows"].append(item("small", "S", catalog="secondary"))
        run_workers(world, 1)
        paths = state["requests"]
        small = next(
            i
            for i, p in enumerate(paths)
            if "/tables?" in p
            and parse_qs(urlsplit(p).query)["catalog_name"] == ["secondary"]
        )
        large = [
            i
            for i, p in enumerate(paths)
            if "/tables?" in p
            and parse_qs(urlsplit(p).query)["catalog_name"] == ["main"]
        ]
        assert small < max(large)


@pytest.mark.parametrize(
    "limits,expected", [((1, 3, 3), 1), ((3, 1, 3), 1), ((3, 3, 1), 1), ((3, 3, 3), 3)]
)
def test_racing_claims_respect_all_capacity_limits_and_fence_expired_attempts(
    world, monkeypatch, limits, expected
):
    # More OS processes than slots must still produce distinct, capacity-limited database claims.
    from datetime import timedelta

    from app.core.config import JobSettings
    from app.source_systems.execution_lease import (
        LeaseLost,
        RunLease,
        database_now,
        require_lease,
    )
    from app.source_systems.sync_service import run_source_system_sync
    from app.unity_catalog.sync.concurrency import claim

    # Racing processes must honor the pinned Unity lease even when their generic lease differs.
    monkeypatch.setenv("SYNC_UNITY_LEASE_SECONDS", "90")
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "true")
    for name, value in zip(("GLOBAL", "SOURCE", "RUN"), limits, strict=True):
        monkeypatch.setenv(f"UNITY_STAGING_DISCOVERY_{name}_LIMIT", str(value))
    db, factory, _, source, _ = world
    with provider(world) as state:
        state["catalogs"] = ["main", "secondary", "third"]
        run = enqueue_source_sync(source, db)
        db.commit()
        for _ in range(4):
            run_source_system_sync(run.id, session_factory=factory)
        schema = db.scalar(text("SELECT current_schema()"))
        db.rollback()
        code = """
import json
from app.core.database import model_registry
from app.core.database.session import SessionLocal
from app.core.config import JobSettings
from app.unity_catalog.sync.concurrency import claim
lease=claim(SessionLocal,JobSettings(stale_run_seconds=60),lambda:False)
print(json.dumps(None if lease is None else {'run_id':lease.run_id,'source_id':lease.source_id,'generation':lease.generation,'token':lease.token,'seconds':lease.seconds,'child_id':lease.child_id,'child_attempt':lease.child_attempt}))
"""
        env = dict(os.environ, PGOPTIONS=f"-csearch_path={schema}")
        processes = [
            subprocess.Popen(
                [sys.executable, "-c", code],
                env=env,
                cwd=Path(__file__).resolve().parents[2],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            for _ in range(8)
        ]
        results = []
        for p in processes:
            out, err = p.communicate(timeout=20)
            assert p.returncode == 0, err.decode()
            result = json.loads(out)
            if result is not None:
                results.append(result)
        assert len(results) == expected
        assert all(r["seconds"] == 90 for r in results)
        assert len({r["child_id"] for r in results}) == expected
        old = RunLease(**results[0], should_stop=lambda: False)
        with factory() as session, session.begin():
            row = session.get_one(StagedCatalogWork, old.child_id)
            assert row.attempt == 1
            row.lease_expires_at = database_now(session) - timedelta(seconds=1)
        replacement = claim(factory, JobSettings(stale_run_seconds=60), lambda: False)
        assert replacement is not None and replacement.seconds == 90
        with factory() as session, session.begin():
            with pytest.raises(LeaseLost):
                require_lease(session, old)
        # No process may claim the public parent while any catalog is unfinished.
        from fastapi import HTTPException

        with pytest.raises(HTTPException) as error:
            run_source_system_sync(run.id, session_factory=factory)
        assert error.value.status_code == 409
        from app.source_systems.progress import cancel_scan

        cancel_scan(source.id, run.id, db, world[2])


@pytest.mark.parametrize("quota_group", [None, "shared-provider"])
def test_two_source_registrations_share_provider_quota(world, monkeypatch, quota_group):
    # Endpoint quotas are not scoped to registration IDs, credentials or parent scan IDs.
    from app.source_systems.model import SourceSystem, SourceSystemConnection
    from app.unity_catalog.sync.staging_model import UnityProviderQuota
    from app.unity_catalog.sync.staging_store import digest
    from tests.connectors.unity_catalog.test_unity_catalog_views_mysql import configure

    db, factory, admin, first, domains = world
    with provider(world) as state:
        cast(dict[str, object], state)["before_request"] = lambda path: time.sleep(0.02)
        original = db.scalar(
            select(SourceSystemConnection).where(
                SourceSystemConnection.source_system_id == first.id
            )
        )
        second = SourceSystem(
            code=first.code + ("_two_group" if quota_group else "_two_endpoint"),
            name="Second registration " + ("group" if quota_group else "endpoint"),
            source_type="unity_catalog",
            data_domain_id=first.data_domain_id,
        )
        db.add(second)
        db.flush()
        db.add(
            SourceSystemConnection(
                source_system_id=second.id,
                connector_type="unity_catalog",
                host=original.host,
                port=original.port,
                username="reader",
                is_enabled=True,
                connection_options_json={"protocol": "http", "authentication": "none"},
            )
        )
        db.commit()
        configure((db, factory, admin, second, domains))
        # Two registrations with different requested rates share the stricter active budget.
        original.connection_options_json = {
            **original.connection_options_json,
            "request_starts_per_second": 25,
            "quota_group": quota_group,
        }
        other = db.scalar(
            select(SourceSystemConnection).where(
                SourceSystemConnection.source_system_id == second.id
            )
        )
        other.connection_options_json = {
            **other.connection_options_json,
            "request_starts_per_second": 10,
            "quota_group": quota_group,
        }
        db.commit()
        starts = []
        cast(dict[str, object], state)["before_request"] = lambda path: starts.append(
            time.monotonic()
        )
        runs = [enqueue_source_sync(source, db) for source in (first, second)]
        db.commit()
        for run in runs:
            processes = workers(world, run.id, 3)
            for p in processes:
                assert p.wait(timeout=40) == 0, (
                    p.stderr.read().decode() if p.stderr else ""
                )
        db.expire_all()
        assert all(
            db.get_one(SourceSystemSyncRun, r.id).status == "succeeded" for r in runs
        )
        quota = db.get_one(
            UnityProviderQuota,
            digest(
                ["group", quota_group]
                if quota_group
                else ["http", original.host.lower().rstrip("."), original.port]
            ),
        )
        assert runs[0].performance_settings is not None
        assert runs[1].performance_settings is not None
        assert runs[0].performance_settings["request_rate"] == 25
        assert runs[1].performance_settings["request_rate"] == 10
        # Server scheduling can add delay; no independent API/worker budget may multiply the 10-RPS floor.
        assert len(starts) > 5
        assert starts[-1] - starts[0] >= (len(starts) - 1) / 10 - 0.15
        assert quota.requests == sum(
            db.get_one(StagedDiscovery, r.id).dispatch["requests"] for r in runs
        )


def test_catalog_page_lookup_is_indexed_at_representative_population(world):
    # Ten thousand unrelated durable namespaces must not be scanned to claim a single catalog page.
    from app.unity_catalog.sync.staging_model import StagedPopulation

    db, factory, _, source, _ = world
    with provider(world):
        run = enqueue_source_sync(source, db)
        db.commit()
        # This fixture's plan probe owns all its evidence and does not touch the retained 100k source.
        db.add(
            StagedDiscovery(
                run_id=run.id, source_id=source.id, input_hash="a" * 64, scope={}
            )
        )
        db.commit()
        with factory() as session, session.begin():
            session.execute(
                text(
                    "INSERT INTO source_staged_population(run_id,epoch,key,operation,catalog,kinds,status) SELECT :run,1,md5(n::text),'schemas','other-'||n::text,'[\"schema\"]'::jsonb,'pending' FROM generate_series(1,10000) n"
                ),
                {"run": run.id},
            )
            session.add(
                StagedPopulation(
                    run_id=run.id,
                    epoch=1,
                    key="z" * 64,
                    operation="schemas",
                    catalog="target",
                    kinds=["schema"],
                    status="pending",
                )
            )
            session.flush()
            session.execute(text("ANALYZE source_staged_population"))
            plan = session.scalar(
                text(
                    "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) SELECT id FROM source_staged_population WHERE run_id=:run AND epoch=1 AND status='pending' AND md5(catalog)=md5('target') AND catalog COLLATE \"C\"='target' ORDER BY id LIMIT 1"
                ),
                {"run": run.id},
            )
            assert "ix_staged_population_catalog" in json.dumps(plan)

            def visits(node):
                return (
                    node.get("Actual Rows", 0) + node.get("Rows Removed by Filter", 0)
                ) * node.get("Actual Loops", 1) + sum(
                    visits(child) for child in node.get("Plans", [])
                )

            assert visits(plan[0]["Plan"]) <= 4
            output = os.environ.get("UNITY_CONCURRENCY_PLAN_OUTPUT")
            if output:
                Path(output).write_text(
                    json.dumps(
                        {
                            "population_rows": 10001,
                            "plan": plan,
                            "bounded_lookup": True,
                        },
                        indent=2,
                    )
                )


def test_real_http_timeout_cannot_mark_unvisited_catalog_missing(world, monkeypatch):
    # A socket deadline on one catalog retains its prior Assets even when the healthy catalog completes.
    from urllib.parse import parse_qs, urlsplit

    monkeypatch.setenv("FIXTURE_HTTP_TIMEOUT", "1")
    with provider(world) as state:
        state["rows"].append(item("retained", "D", catalog="secondary"))
        run_workers(world, 3)
        ids = {a.external_id: a.id for a in assets(world)}
        state["rows"] = [r for r in state["rows"] if r["catalog_name"] != "secondary"]

        def slow(path):
            if "/schemas?" in path and parse_qs(urlsplit(path).query)[
                "catalog_name"
            ] == ["secondary"]:
                time.sleep(1.5)

        cast(dict[str, object], state)["before_request"] = slow
        db = world[0]
        run = enqueue_source_sync(world[3], db)
        db.commit()
        processes = workers(world, run.id, 3)
        for p in processes:
            assert p.wait(timeout=30) == 0, p.stderr.read().decode() if p.stderr else ""
        db.expire_all()
        result = db.get_one(SourceSystemSyncRun, run.id)
        assert result.status == "partially_succeeded"
        assert result.assets_marked_missing == 0
        assert ids == {a.external_id: a.id for a in assets(world)}
        assert all(a.status != "missing" for a in assets(world))


def test_concurrency_preserves_coverage_and_relevant_release_assessment(
    world, monkeypatch
):
    # A real immutable release is assessed by the same finalizer after serial and concurrent discovery.
    from app.data_products.compatibility_model import ProductCompatibilityAssessment
    from app.data_products.model import DataProduct, DataProductRelease
    from app.source_systems.scan_model import DiscoveredContainer
    from app.unity_catalog.sync.generation_coverage import finalization_pending

    db, _, admin, source, domains = world
    with provider(world):
        run_workers(world, 1)
        table = next(a for a in assets(world) if a.name == "first")
        product = DataProduct(
            name="Concurrent release fixture",
            definition="Isolated comparison",
            type="source-system aligned",
            update_frequency="daily",
            data_product_owner_id=admin.id,
            domain_id=domains[0].id,
            certification_status=False,
        )
        db.add(product)
        db.flush()
        baseline = {
            "snapshot_version": 2,
            "elements": {
                "out/table": {
                    "asset_id": table.id,
                    "kind": "table",
                    "qualified_name": table.external_qualified_name,
                    "attributes": {},
                    "metadata": {},
                }
            },
            "asset_identities": {"out/table": {"source_system_id": source.id}},
            "column_populations": {},
            "relationships": [],
            "inputs": {},
        }
        release = DataProductRelease(
            data_product_id=product.id,
            family_id=product.family_id,
            environment=product.environment,
            version="1.0.0",
            declaration_source="generated_ui",
            declaration={"apiVersion": "v1.1.0", "kind": "DataProduct"},
            declaration_sha256="0" * 64,
            schema_snapshot=baseline,
            schema_snapshot_sha256="0" * 64,
            schema_sha256="b7eae1af15b3c6b18e5dffaa2119212acb38ec73286933c76d16c8712e0d90d1",
            standard_version="fixture",
            profile_version="marketplace-publishing-v1",
            policy_version="fixture",
            resolved_references={
                "owner": {"id": admin.id},
                "outputs": {"out": {"id": table.id}},
            },
            validation_report={"valid": True},
            actor_snapshot={},
            channel="steward_ui",
            actor_user_id=admin.id,
        )
        db.add(release)
        db.flush()
        product.current_published_version = release.version
        product.status = "published"
        db.commit()
        snapshots = []
        for count in (1, 3):
            monkeypatch.setenv("UNITY_STAGING_DISCOVERY_RUN_LIMIT", str(count))
            run, _ = run_workers(world, count)
            assessment = db.scalar(
                select(ProductCompatibilityAssessment).where(
                    ProductCompatibilityAssessment.scan_run_id == run.id,
                    ProductCompatibilityAssessment.release_id == release.id,
                )
            )
            assert assessment is not None
            coverage = list(
                db.execute(
                    select(
                        DiscoveredContainer.imported_asset_id,
                        DiscoveredContainer.kind,
                        DiscoveredContainer.enumeration_complete,
                    )
                    .where(DiscoveredContainer.source_system_id == source.id)
                    .order_by(DiscoveredContainer.id)
                )
            )
            snapshots.append(
                (assessment.status, assessment.findings, assessment.warnings, coverage)
            )
            assert not finalization_pending(db, source.id)
            assert (
                db.get_one(DataProductRelease, release.id).schema_snapshot == baseline
            )
        assert snapshots[0] == snapshots[1]


@pytest.mark.parametrize("header_form", ["seconds", "http_date"])
def test_shared_cooldown_respects_each_http_operation_deadline(
    world, monkeypatch, header_form
):
    # A provider's long cooldown suppresses every worker without holding them indefinitely or inventing coverage.
    from datetime import UTC, datetime, timedelta
    from email.utils import format_datetime

    monkeypatch.setenv("FIXTURE_HTTP_TIMEOUT", "1")
    db = world[0]
    header = (
        "30"
        if header_form == "seconds"
        else format_datetime(datetime.now(UTC) + timedelta(seconds=30), usegmt=True)
    )
    with provider(world) as state:

        def respond(handler):
            if "/schemas?" in handler.path:
                handler.send_response(429)
                handler.send_header("Retry-After", header)
                handler.end_headers()
                return True
            return False

        cast(dict[str, object], state)["respond"] = respond
        run = enqueue_source_sync(world[3], db)
        db.commit()
        started = time.monotonic()
        processes = workers(world, run.id, 3)
        for p in processes:
            assert p.wait(timeout=20) == 0, p.stderr.read().decode() if p.stderr else ""
        assert time.monotonic() - started < 15
        db.expire_all()
        result = db.get_one(SourceSystemSyncRun, run.id)
        assert result.status == "partially_succeeded"
        assert result.assets_marked_missing == 0


def test_pending_same_source_request_cannot_block_parked_parent(world, monkeypatch):
    # A later request must neither claim the Source nor prevent the earlier parent's children from progressing.
    from app.core.config import JobSettings

    monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "true")
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_MODE", "verify")
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_MODE", "bulk")
    with provider(world):
        db, factory, _admin, source, _domains = world
        first = enqueue_source_sync(source, db)
        db.commit()
        second = enqueue_source_sync(source, db)
        db.commit()
        settings = JobSettings(unity_discovery_mode="staged", stale_run_seconds=60)
        from app.source_systems import jobs

        monkeypatch.setattr(jobs, "SessionLocal", factory)
        for _ in range(500):
            db.expire_all()
            assert db.get_one(SourceSystemSyncRun, second.id).started_at is None
            db.rollback()
            jobs.process_next_sync(settings=settings)
            db.expire_all()
            if db.get_one(SourceSystemSyncRun, first.id).status == "succeeded":
                break
            db.rollback()
        assert db.get_one(SourceSystemSyncRun, first.id).status == "succeeded"


def test_delegated_table_exclusions_do_not_create_unresolved_containment(world):
    # A table deliberately held out of import must not leave a containment edge demanding a nonexistent Asset.
    from uuid import uuid4

    from app.source_systems import filter_group_service
    from app.source_systems.filter_group_schemas import GroupInput, GroupSaveInput
    from app.source_systems.scan_schemas import (
        DomainRuleInput,
        FilterGroupPolicyInput,
        GroupFilterInput,
        PolicyInput,
        ScopeRuleInput,
    )
    from tests.source_systems.test_scan_policy_mysql import apply, draft

    db, _factory, admin, source, domains = world
    with provider(world) as state:
        key = str(uuid4())
        settings = PolicyInput(
            catalog_review_enabled=True,
            default_scan_action="exclude",
            scope_rules=[
                ScopeRuleInput(
                    name="Main",
                    kind="catalog",
                    pattern="main",
                    action="include",
                    logical_key=key,
                )
            ],
            domain_rules=[
                DomainRuleInput(
                    name="Main",
                    kind="catalog",
                    pattern="main",
                    action="domain",
                    domain_id=domains[0].id,
                    logical_key=key,
                )
            ],
        )
        apply(world, draft(world, settings))
        from tests.source_systems.test_filter_groups_mysql import discover_catalog

        discover_catalog(db, source, "main")
        group = filter_group_service.manage_group(
            db,
            admin,
            source.id,
            GroupInput(name="Main exclusions", domain_id=domains[0].id),
        )
        filter_group_service.save_filters(
            db,
            admin,
            source.id,
            group.id,
            GroupSaveInput(
                group_revision=group.revision,
                active_policy_id=None,
                settings=FilterGroupPolicyInput(
                    scope_rules=[
                        GroupFilterInput(
                            name="Test tables",
                            kind="table",
                            match="glob",
                            pattern="test_*",
                        )
                    ]
                ),
            ),
        )
        state["rows"].append(item("test_hidden", "excluded-table"))
        first, _ = run_workers(world, 3)
        assert first.assets_created > 0
        retained = {asset.external_id: asset.id for asset in assets(world)}
        assert not any(asset.name == "test_hidden" for asset in assets(world))
        second, _ = run_workers(world, 3)
        assert second.assets_created == 0
        assert retained == {asset.external_id: asset.id for asset in assets(world)}
