"""Actual process coordination, crash recovery and fencing on module-owned MySQL schemas."""

import io
import json
import logging
import multiprocessing
import os
import signal
import sys
import time
import traceback
from datetime import timedelta
from functools import partial
from multiprocessing.context import SpawnProcess
from multiprocessing.synchronize import Event as ProcessEvent
from pathlib import Path
from threading import Event

import pytest
from fastapi import HTTPException
from pydantic import SecretStr
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.orm import sessionmaker

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.assets.model import Asset, AssetRelationship
from app.assets.service import _utcnow
from app.audit.context import AuditContext, bind_audit_context
from app.connectors import ConnectorRegistry
from app.connectors.lineage import FileLineageProvider, LineagePage
from app.connectors.models import DiscoveredAsset, DiscoveryBatch
from app.connectors.mysql.mapping import MySQLSyncPolicy, qualified_name
from app.core.config import JobSettings
from app.core.credentials import encrypt_password
from app.source_systems import filter_group_service, jobs
from app.source_systems.connection_service import update_source_connection
from app.source_systems.execution_lease import LeaseLost, database_now, fenced_run
from app.source_systems.filter_group_model import FilterGroup
from app.source_systems.filter_group_schemas import GroupDraftInput, GroupMembersInput
from app.source_systems.jobs import enqueue_source_sync, fail_stale_syncs
from app.source_systems.lineage_model import SourceLineageObservation
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
    SourceSystemSyncSchedule,
)
from app.source_systems.scan_schemas import PolicyInput, ScopeRuleInput
from app.source_systems.scan_service import get_policy, preview, publish, save_draft
from app.source_systems.schemas import SourceSystemConnectionUpdate
from app.source_systems.sync_service import _claim, run_source_system_sync
from app.users.model import User
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assert_governance,
    govern,
)
from tests.source_systems.test_filter_groups_mysql import delegation as delegation
from tests.source_systems.test_filter_groups_mysql import mapping_key
from tests.source_systems.test_filter_groups_mysql import publish as publish_group
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_sync_orchestration_mysql import FakeConnector

SECRET = "synthetic-concurrency-credential-do-not-log"
# Independent workers must not inherit the API and heartbeat threads running in the test process.
MP = multiprocessing.get_context("spawn")


class ScanWorkerProcess(SpawnProcess):
    # Keep synchronization handles alive until the independent worker has opened them.
    synchronization: tuple[ProcessEvent, ProcessEvent] | None = None


def child_factory(url):
    # Child processes own fresh connections; no inherited pooled connection is used by another worker.
    engine = create_engine(url, pool_pre_ping=True)
    maker = sessionmaker(engine, expire_on_commit=False)

    def session():
        # Worker mutations use the same system audit attribution as the ordinary background service.
        db = maker()
        bind_audit_context(db, AuditContext.for_system("source-system-scanner"))
        db.info["include_excluded_assets"] = True
        return db

    return engine, session


def worker(url, run_id, code, entered, release, output, mode="normal"):
    # Process signals exercise real graceful cancellation; SIGKILL removes the heartbeat thread as well.
    engine, factory = child_factory(url)
    if mode in {"timeout_retry", "poll_claim_other_source"}:

        @event.listens_for(engine, "connect")
        def short_timeout(connection, _record):
            # Only this controlled process uses a one-second lock wait, allowing deterministic retry synchronization.
            cursor = connection.cursor()
            cursor.execute("SET lock_timeout = '1s'")
            connection.commit()
            cursor.close()

    stop = Event()
    signal.signal(signal.SIGTERM, lambda *_args: stop.set())
    logs = io.StringIO()
    details = {}

    class SafeHandler(logging.StreamHandler):
        def emit(self, record):
            # Debug only exception classes/line numbers in controlled fixtures; never expose driver/provider messages.
            if mode == "timeout_retry" and str(record.msg).startswith(
                "scan.retry_scheduled"
            ):
                entered.set()
            if sys.exc_info()[1] is not None:
                details["exception_class"] = type(sys.exc_info()[1]).__name__
                details["db_sqlstate"] = getattr(
                    getattr(sys.exc_info()[1], "orig", None), "sqlstate", None
                )
                details["frames"] = [
                    (frame.name, frame.lineno)
                    for frame in traceback.extract_tb(sys.exc_info()[2])
                ]
            super().emit(record)

    handler = SafeHandler(logs)
    logging.getLogger("app.source_systems").addHandler(handler)

    def asset(kind, *names):
        # Stable normalized source identities exercise the ordinary Asset/column/containment repositories.
        return DiscoveredAsset(
            asset_type_code=kind,
            name=names[-1],
            external_qualified_name=qualified_name(code, *names),
            parent_external_qualified_name=qualified_name(code, *names[:-1])
            if len(names) > 1
            else None,
            attributes={"data_type": "INT"} if kind == "column" else {},
        )

    def discovery(_scope):
        # The event fires only after the preceding batch has committed, making crash timing deterministic.
        first = [
            asset("database", "finance"),
            asset("table", "finance", "first"),
            asset("column", "finance", "first", "id"),
        ]
        if mode in {"crash", "retry"}:
            first.extend(
                [
                    asset("table", "finance", "new"),
                    asset("column", "finance", "new", "id"),
                ]
            )
        yield DiscoveryBatch(assets=tuple(first), is_complete=False)
        if mode in {"block", "crash", "error"}:
            entered.set()
            if mode == "error":
                raise RuntimeError(SECRET)
            deadline = time.monotonic() + 85
            while not release.wait(0.05):
                if stop.is_set():
                    return
                if time.monotonic() > deadline:
                    raise RuntimeError("Fixture release timeout")
        yield DiscoveryBatch(
            assets=(
                asset("table", "finance", "second"),
                asset("column", "finance", "second", "id"),
            ),
            is_complete=False,
        )
        yield DiscoveryBatch(is_complete=True)

    class Connector(FakeConnector):
        def lineage_provider(self, fixture=None):
            # Explicit test evidence uses the real generic lineage persistence and endpoint checks.
            assert fixture is not None
            if mode == "lineage_block":

                class PausedProvider(FileLineageProvider):
                    def fetch(self, identities, *, is_cancelled, timeout_seconds):
                        # Pause after the first page commits to exercise fencing of lineage progress/final coverage.
                        for page in super().fetch(
                            identities,
                            is_cancelled=is_cancelled,
                            timeout_seconds=timeout_seconds,
                        ):
                            yield page.model_copy(update={"complete": False})
                        entered.set()
                        deadline = time.monotonic() + 85
                        while not release.wait(0.05):
                            if is_cancelled():
                                return
                            if time.monotonic() > deadline:
                                raise RuntimeError("Fixture lineage release timeout")
                        yield LineagePage(complete=True)

                return PausedProvider(fixture)
            return FileLineageProvider(fixture)

    registry = ConnectorRegistry()
    registry.register(
        "mysql",
        lambda **_kwargs: Connector(discovery),
        sync_policy_factory=MySQLSyncPolicy,
    )
    try:
        if mode in {"poll_claim", "poll_claim_other_source"}:
            # Exercise the real polling loop: a busy source must defer without terminating its worker process.
            jobs.SessionLocal = factory
            jobs.run_source_system_sync = partial(
                run_source_system_sync, registry=registry, session_factory=factory
            )
            output.put(
                {
                    "processed": jobs.process_next_sync(
                        settings=JobSettings(stale_run_seconds=60),
                        should_stop=stop.is_set,
                    ),
                    "logs": logs.getvalue(),
                }
            )
            return
        result = run_source_system_sync(
            run_id,
            registry=registry,
            session_factory=factory,
            settings=JobSettings(stale_run_seconds=60, batch_size=5),
            should_stop=stop.is_set,
        )
        output.put(
            {
                "status": result.status,
                "error": result.error_code,
                "run": result.id,
                "logs": logs.getvalue(),
                "debug": details,
            }
        )
    except HTTPException as error:
        output.put({"http": error.status_code, "logs": logs.getvalue()})
    except Exception:
        # Test harness failures remain fixed diagnostics, just like worker-level failures.
        output.put({"harness_error": True, "logs": logs.getvalue()})
    finally:
        logging.getLogger("app.source_systems").removeHandler(handler)
        engine.dispose()


def trigger(url, source_id, admin_id, barrier, output, kind):
    # Manual API orchestration and the actual scheduler contend in separate processes for the same source row.
    engine, factory = child_factory(url)
    try:
        barrier.wait(timeout=10)
        if kind == "scheduled":
            from app.source_systems import scheduler

            scheduler.SessionLocal = factory
            output.put({"scheduled": scheduler.schedule_due_syncs()})
        elif kind == "api":
            with factory() as db, db.begin():
                source = db.get_one(SourceSystem, source_id)
                try:
                    queued = enqueue_source_sync(source, db, trigger_type="api")
                    output.put({"api": queued.id})
                except HTTPException as error:
                    output.put({"api_http": error.status_code})
        else:
            from app.source_systems.operations_service import request_manual_sync

            with factory() as db:
                try:
                    result = request_manual_sync(
                        source_id, db, db.get_one(User, admin_id)
                    )
                    output.put({"manual": result.id})
                except HTTPException as error:
                    output.put({"manual_http": error.status_code})
    finally:
        engine.dispose()


def enqueue(world):
    # The service now takes its own source lock, protecting even internal callers that did not lock beforehand.
    db, _, _, source, _ = world
    db.refresh(source)
    run = enqueue_source_sync(source, db)
    db.commit()
    return run.id


def setup_lineage(world):
    # These are labelled process-test observations, never native MySQL/Unity lineage claims.
    db, _, _, source, _ = world
    source.import_lineage = True
    source.lineage_configuration = {
        "provider": "fixture_file",
        "fixture": {
            "version": 1,
            "provider_id": "process_coordination",
            "complete": True,
            "observations": [
                {
                    "upstream": {
                        "qualified_name": qualified_name(
                            source.code, "finance", "first"
                        )
                    },
                    "downstream": {
                        "qualified_name": qualified_name(
                            source.code, "finance", "second"
                        )
                    },
                }
            ],
        },
    }
    db.commit()


def start(world, run_id, *, mode="normal", release=None):
    # Events and output queues carry no database credentials; the connection URL stays in process memory.
    entered, output = MP.Event(), MP.Queue()
    release = release or MP.Event()
    url = world[1].kw["bind"].url
    process = ScanWorkerProcess(
        target=worker, args=(url, run_id, world[3].code, entered, release, output, mode)
    )
    process.start()
    # Spawned children must open these handles before optional returned events can be discarded.
    process.synchronization = (entered, release)
    return process, entered, release, output


def finish(process, output):
    # Every process has a bounded join and is cleaned up on test failure as well.
    process.join(timeout=15)
    if process.is_alive():
        process.kill()
        process.join(timeout=5)
        pytest.fail("Fixture process did not finish within 15 seconds")
    assert process.exitcode == 0
    return output.get(timeout=3)


def run_complete(world, *, mode="normal"):
    # A complete run is a real separate process, including the generic lineage collector.
    run_id = enqueue(world)
    process, _, _, output = start(world, run_id, mode=mode)
    result = finish(process, output)
    world[0].expire_all()
    assert result["status"] == "succeeded", result
    return run_id


def state(world):
    # Compare stable identities and semantic rows rather than counters or a hidden button.
    db = world[0]
    db.expire_all()
    assets = list(
        db.scalars(select(Asset).where(Asset.source_system_id == world[3].id))
    )
    ids = [a.id for a in assets]
    edges = list(
        db.scalars(
            select(AssetRelationship).where(AssetRelationship.source_asset_id.in_(ids))
        )
    )
    evidence = list(
        db.scalars(
            select(SourceLineageObservation).where(
                SourceLineageObservation.source_system_id == world[3].id
            )
        )
    )
    return (
        {
            a.id: (
                a.name,
                a.asset_type_id,
                a.description,
                a.data_owner_id,
                a.data_domain_id,
                a.status,
                a.effective_data_domain_id,
                a.metadata_updated_at,
            )
            for a in assets
        },
        {
            e.id: (e.relationship_type_id, e.source_asset_id, e.target_asset_id)
            for e in edges
        },
        {
            e.id: (e.upstream_asset_id, e.downstream_asset_id, e.relationship_id)
            for e in evidence
        },
    )


def test_manual_scheduler_and_competing_workers_serialize_across_processes(world):
    # Distinct internal triggers retain queued work; two workers cannot own the same execution.
    setup_lineage(world)
    db, factory, admin, source, _ = world
    db.add(
        SourceSystemSyncSchedule(
            source_system_id=source.id,
            is_enabled=True,
            interval_minutes=10,
            next_run_at=_utcnow() - timedelta(minutes=1),
        )
    )
    db.commit()
    barrier, output = MP.Barrier(3), MP.Queue()
    url = factory.kw["bind"].url
    processes = [
        MP.Process(
            target=trigger, args=(url, source.id, admin.id, barrier, output, kind)
        )
        for kind in ("manual", "scheduled", "api")
    ]
    for process in processes:
        process.start()
    for process in processes:
        process.join(timeout=15)
        assert not process.is_alive() and process.exitcode == 0
    results = [output.get(timeout=3) for _ in processes]
    # The scheduler skips a locked Source and enqueues the due occurrence on its next poll.
    if {"scheduled": 0} in results:
        retry_barrier = MP.Barrier(1)
        retry = MP.Process(
            target=trigger,
            args=(url, source.id, admin.id, retry_barrier, output, "scheduled"),
        )
        retry.start()
        retry.join(timeout=15)
        assert not retry.is_alive() and retry.exitcode == 0
        results[results.index({"scheduled": 0})] = output.get(timeout=3)
    db.expire_all()
    active = list(
        db.scalars(
            select(SourceSystemSyncRun)
            .where(
                SourceSystemSyncRun.source_system_id == source.id,
                SourceSystemSyncRun.status.in_(("queued", "running")),
            )
            .order_by(SourceSystemSyncRun.id)
        )
    )
    assert len(active) == 3, results
    assert (
        sum("manual" in r or "api" in r or r.get("scheduled") == 1 for r in results)
        == 3
    )
    owner, entered, release, owned_output = start(world, active[0].id, mode="block")
    try:
        assert entered.wait(timeout=10)
        contender, _, _, contender_output = start(world, active[0].id)
        assert finish(contender, contender_output)["http"] == 409
    finally:
        release.set()
    assert finish(owner, owned_output)["status"] == "succeeded"
    db.expire_all()
    assert [db.get_one(SourceSystemSyncRun, run.id).status for run in active] == [
        "succeeded",
        "queued",
        "queued",
    ]
    for pending in active[1:]:
        process, _, _, output = start(world, pending.id)
        assert finish(process, output)["status"] == "succeeded"


def test_busy_source_claim_defers_without_crashing_polling_worker(world):
    # Administrative or concurrent batch locks must not turn ordinary queue contention into a worker outage.
    setup_lineage(world)
    db, factory, _, source, _ = world
    run_id = enqueue(world)
    with factory() as locking, locking.begin():
        locking.scalar(
            select(SourceSystem.id)
            .where(SourceSystem.id == source.id)
            .with_for_update()
        )
        process, _, _, output = start(world, run_id, mode="poll_claim")
        result = finish(process, output)
        assert result.get("processed") is False, result
    db.expire_all()
    assert db.get_one(SourceSystemSyncRun, run_id).status == "queued"
    process, _, _, output = start(world, run_id)
    assert finish(process, output)["status"] == "succeeded"


def test_claim_never_locks_another_sources_running_run(world):
    # Current status checks must stay inside the source boundary, even when MySQL prefers its global status index.
    setup_lineage(world)
    db, factory, admin, source, domains = world
    first_id = enqueue(world)
    first_lease = _claim(first_id, factory, JobSettings(stale_run_seconds=60))
    second = SourceSystem(
        code=source.code + "_independent",
        name=source.name + " independent",
        source_type="mysql",
        data_domain_id=domains[0].id,
    )
    db.add(second)
    db.flush()
    db.add(
        SourceSystemConnection(
            source_system_id=second.id,
            connector_type="mysql",
            host="localhost",
            port=3306,
            username="fixture",
            encrypted_password=encrypt_password(SecretStr(SECRET)),
            is_enabled=True,
        )
    )
    db.commit()
    second_world = (db, factory, admin, second, domains)
    setup_lineage(second_world)
    second_id = enqueue(second_world)
    with factory() as locking, locking.begin():
        locking.scalar(
            select(SourceSystemSyncRun.id)
            .where(SourceSystemSyncRun.id == first_id)
            .with_for_update()
        )
        process, _, _, output = start(
            second_world, second_id, mode="poll_claim_other_source"
        )
        result = finish(process, output)
        assert result.get("processed") is True, result
    db.expire_all()
    assert db.get_one(SourceSystemSyncRun, second_id).status == "succeeded"
    with factory() as cleanup, cleanup.begin():
        fenced_run(cleanup, first_lease, terminal=True).status = "cancelled"


@pytest.mark.parametrize("attempt", range(3))
def test_different_sources_execute_independently(world, attempt):
    # Both processes reach their committed import boundary before either is released.
    setup_lineage(world)
    db, factory, admin, source, domains = world
    second = SourceSystem(
        code=source.code + "_second",
        name=source.name + " second",
        source_type="mysql",
        data_domain_id=domains[0].id,
    )
    db.add(second)
    db.flush()
    db.add(
        SourceSystemConnection(
            source_system_id=second.id,
            connector_type="mysql",
            host="localhost",
            port=3306,
            username="fixture",
            encrypted_password=encrypt_password(SecretStr(SECRET)),
            is_enabled=True,
        )
    )
    db.commit()
    other = (db, factory, admin, second, domains)
    first_run, second_run = enqueue(world), enqueue(other)
    release = MP.Event()
    one, first_entered, _, first_output = start(
        world, first_run, mode="block", release=release
    )
    two, second_entered, _, second_output = start(
        other, second_run, mode="block", release=release
    )
    try:
        assert first_entered.wait(timeout=10) and second_entered.wait(timeout=10)
    finally:
        release.set()
    results = [finish(one, first_output), finish(two, second_output)]
    if not all(result.get("status") == "succeeded" for result in results):
        Path("/tmp/scan-independent-safe-debug.json").write_text(json.dumps(results))
    assert all(result.get("status") == "succeeded" for result in results), json.dumps(
        results
    )


def test_actual_kill_recovery_window_retry_idempotency_and_governance(
    world, monkeypatch
):
    # A real SIGKILL stops heartbeats; recovery occurs after the configured 60-second lease, not a fabricated status.
    setup_lineage(world)
    run_complete(world)
    db, factory, _, source, _ = world
    first = db.scalar(
        select(Asset).where(Asset.source_system_id == source.id, Asset.name == "first")
    )
    assert first
    retained = govern(world, first)
    run_id = enqueue(world)
    process, entered, _, output = start(world, run_id, mode="crash")
    assert entered.wait(timeout=10)
    process.kill()
    process.join(timeout=5)
    assert process.exitcode == -signal.SIGKILL
    monkeypatch.setattr(jobs, "SessionLocal", factory)
    assert fail_stale_syncs(JobSettings(stale_run_seconds=60)) == 0
    deadline = time.monotonic() + 68
    recovered = 0
    while time.monotonic() < deadline and not recovered:
        recovered = fail_stale_syncs(JobSettings(stale_run_seconds=60))
        if not recovered:
            time.sleep(0.5)
    assert recovered == 1
    db.expire_all()
    stale = db.get_one(SourceSystemSyncRun, run_id)
    assert (
        stale.status == "failed"
        and stale.error_code == "stale_worker"
        and stale.assets_marked_missing == 0
    )
    assert_governance(world, retained)
    run_complete(world, mode="retry")
    before = state(world)
    run_complete(world, mode="retry")
    assert state(world) == before
    assert_governance(world, retained)


def test_expired_live_owner_cannot_write_or_finalize_after_replacement(
    world, monkeypatch
):
    # Deterministic database expiry permits takeover while the old process is still alive in discovery.
    setup_lineage(world)
    db, factory, _, _, _ = world
    old_id = enqueue(world)
    old, entered, release, output = start(world, old_id, mode="block")
    try:
        assert entered.wait(timeout=10)
        with factory() as connection, connection.begin():
            row = connection.get_one(SourceSystemSyncRun, old_id)
            row.lease_expires_at = database_now(connection) - timedelta(seconds=1)
        monkeypatch.setattr(jobs, "SessionLocal", factory)
        assert fail_stale_syncs(JobSettings(stale_run_seconds=60)) == 1
        db.expire_all()
        source = world[3]
        admin = world[2]
        changed = save_draft(
            db,
            admin,
            source.id,
            PolicyInput(
                scope_rules=[
                    ScopeRuleInput(
                        name="Newer exclusion",
                        kind="database",
                        pattern="finance",
                        action="exclude",
                    )
                ]
            ),
        )
        publish(
            db,
            admin,
            source.id,
            changed.id,
            preview(db, source, get_policy(db, source.id, changed.id)).token,
            False,
        )
        new_id = run_complete(world)
        before = state(world)
        assert before[0] == {}
    finally:
        release.set()
    result = finish(old, output)
    assert result["status"] == "failed" and result["error"] == "stale_worker"
    assert state(world) == before
    db.expire_all()
    assert db.get_one(SourceSystemSyncRun, old_id).assets_marked_missing == 0
    assert db.get_one(SourceSystemSyncRun, new_id).status == "succeeded"
    assert db.get_one(SourceSystem, world[3].id).active_scan_policy_id == changed.id


def test_sigterm_cancellation_keeps_committed_import_and_never_runs_missing(world):
    # Graceful process cancellation retains prior commits and an unseen existing Asset's lifecycle.
    setup_lineage(world)
    run_complete(world)
    db = world[0]
    second = db.scalar(
        select(Asset).where(
            Asset.source_system_id == world[3].id, Asset.name == "second"
        )
    )
    assert second
    second.status = "deprecated"
    db.commit()
    run_id = enqueue(world)
    process, entered, _, output = start(world, run_id, mode="block")
    assert entered.wait(timeout=10)
    assert process.pid is not None
    os.kill(process.pid, signal.SIGTERM)
    result = finish(process, output)
    assert result["status"] == "cancelled" and result["error"] == "worker_shutdown"
    db.expire_all()
    assert db.get_one(Asset, second.id).status == "deprecated"
    run = db.get_one(SourceSystemSyncRun, run_id)
    assert run.assets_discovered > 0 and run.assets_marked_missing == 0


def test_policy_draft_changes_reject_publication_then_next_run_uses_new_version(world):
    # Published state cannot change underneath active scans; editable drafts do not alter their immutable pins.
    setup_lineage(world)
    db, _, admin, source, _ = world
    run_id = enqueue(world)
    process, entered, release, output = start(world, run_id, mode="block")
    try:
        assert entered.wait(timeout=10)
        old_policy = db.get_one(SourceSystemSyncRun, run_id).scan_policy_id
        draft = save_draft(
            db,
            admin,
            source.id,
            PolicyInput(
                scope_rules=[
                    ScopeRuleInput(
                        name="Hold",
                        kind="database",
                        pattern="finance",
                        action="exclude",
                    )
                ]
            ),
        )
        with pytest.raises(HTTPException) as error:
            publish(
                db,
                admin,
                source.id,
                draft.id,
                preview(db, source, get_policy(db, source.id, draft.id)).token,
                False,
            )
        assert error.value.status_code == 409
        db.rollback()
        with pytest.raises(HTTPException) as connection_error:
            update_source_connection(
                source.id, SourceSystemConnectionUpdate(host="another-host"), db, admin
            )
        assert connection_error.value.status_code == 409
        db.rollback()
    finally:
        release.set()
    assert finish(process, output)["status"] == "succeeded"
    db.expire_all()
    record = get_policy(db, source.id, draft.id)
    publish(db, admin, source.id, record.id, preview(db, source, record).token, False)
    new_id = run_complete(world)
    db.expire_all()
    assert db.get_one(SourceSystemSyncRun, run_id).scan_policy_id == old_policy
    assert (
        db.get_one(SourceSystemSyncRun, new_id).scan_policy_id
        == record.id
        != old_policy
    )
    assert db.get_one(SourceSystem, source.id).active_scan_policy_id == record.id


def test_editor_revocation_during_scan_never_removes_source_inclusion(
    delegation, world
):
    # Revocation stops further edits immediately while the running scan retains its pinned source inclusion.
    db, _, admin, source, _, team, _, _, group_id, _ = delegation
    # This process harness supplies MySQL observations, while the shared group fixture describes Unity metadata.
    group = db.get_one(FilterGroup, group_id)
    key = mapping_key(db, source, group)
    # MySQL retains mapping-based groups; Domain-based groups belong to Unity Catalog connections.
    group.domain_id = None
    group.source_rule_key = key
    source.source_type = "mysql"
    db.commit()
    policy = publish_group(delegation)
    setup_lineage(world)
    run_id = enqueue(world)
    process, entered, release, output = start(world, run_id, mode="block")
    try:
        assert entered.wait(timeout=10)
        changed = filter_group_service.set_members(
            db,
            admin,
            source.id,
            group_id,
            GroupMembersInput(
                revision=db.get_one(FilterGroup, group_id).revision, user_ids=[]
            ),
        )
        assert changed.members == []
        with pytest.raises(HTTPException):
            filter_group_service.save_policy(
                db, team, source.id, group_id, GroupDraftInput(settings=PolicyInput())
            )
        db.rollback()
    finally:
        release.set()
    assert finish(process, output)["status"] == "succeeded"
    db.expire_all()
    new_id = run_complete(world)
    db.expire_all()
    old, new = (
        db.get_one(SourceSystemSyncRun, run_id),
        db.get_one(SourceSystemSyncRun, new_id),
    )
    assert old.mapping_snapshot["groups"][0]["policy_id"] == policy.id
    assert old.assets_discovered > 0 and new.assets_discovered > 0


def test_error_and_recovery_logs_never_include_provider_credentials(world):
    # A credential-bearing adapter exception is sanitized at the job boundary and never echoed in captured recovery logs.
    setup_lineage(world)
    run_id = enqueue(world)
    process, _, _, output = start(world, run_id, mode="error")
    result = finish(process, output)
    assert result["status"] == "failed" and SECRET not in result["logs"]
    world[0].expire_all()
    run = world[0].get_one(SourceSystemSyncRun, run_id)
    assert SECRET not in (run.error_message or "") and run.assets_marked_missing == 0


def test_expiry_before_commit_rolls_back_the_whole_safe_unit(world):
    # The commit fence closes the validation-to-commit gap, even before any replacement has claimed ownership.
    setup_lineage(world)
    run_complete(world)
    db, factory, _, source, _ = world
    first = db.scalar(
        select(Asset).where(Asset.source_system_id == source.id, Asset.name == "first")
    )
    assert first
    first_id = first.id
    run_id = enqueue(world)
    lease = _claim(run_id, factory, JobSettings(stale_run_seconds=60))
    with pytest.raises(LeaseLost):
        with factory() as writing, writing.begin():
            run = fenced_run(writing, lease)
            writing.get_one(Asset, first_id).name = "must-not-commit"
            run.lease_expires_at = database_now(writing) - timedelta(seconds=1)
            writing.flush()
    db.expire_all()
    assert db.get_one(Asset, first_id).name == "first"
    with factory() as cleanup, cleanup.begin():
        fenced_run(cleanup, lease, terminal=True).status = "cancelled"


def test_long_discovery_renews_lease_and_recovers_abandoned_peer(world):
    # Heartbeats and peer recovery continue during remote I/O, with no import transaction kept open.
    setup_lineage(world)
    db, factory, _, source, _ = world
    peer = SourceSystem(
        code=source.code + "_abandoned",
        name=source.name + " abandoned",
        source_type="mysql",
    )
    db.add(peer)
    db.flush()
    abandoned = SourceSystemSyncRun(
        source_system_id=peer.id,
        trigger_type="manual",
        status="running",
        heartbeat_at=_utcnow() - timedelta(hours=1),
        lease_expires_at=_utcnow() - timedelta(hours=1),
    )
    db.add(abandoned)
    db.commit()
    abandoned_id = abandoned.id
    run_id = enqueue(world)
    process, entered, release, output = start(world, run_id, mode="block")
    try:
        assert entered.wait(timeout=10)
        with factory() as checking:
            first_expiry = checking.get_one(
                SourceSystemSyncRun, run_id
            ).lease_expires_at
        deadline = time.monotonic() + 28
        renewed = False
        while time.monotonic() < deadline:
            with factory() as checking:
                renewed = (
                    checking.get_one(SourceSystemSyncRun, run_id).lease_expires_at
                    > first_expiry
                )
                recovered = (
                    checking.get_one(SourceSystemSyncRun, abandoned_id).status
                    == "failed"
                )
            if renewed and recovered:
                break
            time.sleep(0.2)
        assert renewed and recovered
    finally:
        release.set()
    result = finish(process, output)
    assert result["status"] == "succeeded" and SECRET not in result["logs"]


def test_lock_timeout_retries_only_rolled_back_fenced_unit(world):
    # A real MySQL lock timeout is retried without duplicate identities, edges, evidence or governance changes.
    setup_lineage(world)
    run_complete(world)
    db, factory, _, source, _ = world
    first = db.scalar(
        select(Asset).where(Asset.source_system_id == source.id, Asset.name == "first")
    )
    assert first
    first_id = first.id
    before = state(world)
    run_id = enqueue(world)
    with factory() as holding, holding.begin():
        holding.execute(
            text("SELECT id FROM asset WHERE id=:id FOR UPDATE"), {"id": first_id}
        )
        process, retry_seen, _, output = start(world, run_id, mode="timeout_retry")
        assert retry_seen.wait(timeout=10)
    result = finish(process, output)
    assert result["status"] == "succeeded" and "scan.retry_scheduled" in result["logs"]
    assert state(world) == before


def test_lineage_pages_and_outcome_are_fenced_after_takeover(world, monkeypatch):
    # The old process cannot refresh evidence, complete its outcome, or reconcile after a new worker takes over.
    setup_lineage(world)
    db, factory, _, _, _ = world
    old_id = enqueue(world)
    old, entered, release, output = start(world, old_id, mode="lineage_block")
    try:
        assert entered.wait(timeout=10)
        db.expire_all()
        progress = db.get_one(SourceSystemSyncRun, old_id).lineage_result
        assert (
            progress
            and progress["relationships_created"] == 1
            and progress["status"] == "partial"
        )
        with factory() as expiring, expiring.begin():
            expiring.get_one(SourceSystemSyncRun, old_id).lease_expires_at = (
                database_now(expiring) - timedelta(seconds=1)
            )
        monkeypatch.setattr(jobs, "SessionLocal", factory)
        assert fail_stale_syncs(JobSettings(stale_run_seconds=60)) == 1
        new_id = run_complete(world)
        before = state(world)
    finally:
        release.set()
    assert finish(old, output)["status"] == "failed"
    assert state(world) == before
    db.expire_all()
    assert all(
        row.last_run_id == new_id
        for row in db.scalars(
            select(SourceLineageObservation).where(
                SourceLineageObservation.source_system_id == world[3].id
            )
        )
    )
    assert db.get_one(SourceSystemSyncRun, old_id).lineage_result == progress


def test_cancellation_during_final_reconciliation_rolls_back_missing_changes(
    world, monkeypatch
):
    # Even cancellation after missing updates were staged must roll back that terminal transaction atomically.
    from app.assets import source_sync_service

    setup_lineage(world)
    run_complete(world)
    db, factory, _, source, _ = world
    before = state(world)
    source.import_lineage = False
    db.commit()
    stopped = Event()
    original = source_sync_service.mark_assets_missing
    marked = []

    def mark_then_stop(session, assets):
        # This is a deterministic signal boundary after real SQL missing updates, rather than a mocked reconciliation.
        count = original(session, assets)
        marked.append(count)
        stopped.set()
        return count

    monkeypatch.setattr(source_sync_service, "mark_assets_missing", mark_then_stop)

    def discovery(_scope):
        yield DiscoveryBatch(
            assets=(
                DiscoveredAsset(
                    asset_type_code="database",
                    name="finance",
                    external_qualified_name=qualified_name(source.code, "finance"),
                ),
            ),
            is_complete=False,
        )
        yield DiscoveryBatch(is_complete=True)

    registry = ConnectorRegistry()
    registry.register(
        "mysql",
        lambda **_kwargs: FakeConnector(discovery),
        sync_policy_factory=MySQLSyncPolicy,
    )
    result = run_source_system_sync(
        enqueue(world),
        registry=registry,
        session_factory=factory,
        should_stop=stopped.is_set,
    )
    assert marked and marked[0] > 0
    assert result.status == "cancelled" and result.assets_marked_missing == 0
    assert state(world) == before
