"""Bounded claims retain real PostgreSQL page transactions and process ownership."""

import logging
from collections import defaultdict
from contextlib import contextmanager
from threading import get_ident
from time import monotonic, sleep
from typing import cast

import pytest
from pydantic import ValidationError
from sqlalchemy import event, func, select, text

from app.core.config import JobSettings, UnityStagingSettings
from app.source_systems.execution_lease import LeaseLost, fenced_run
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.sync_service import run_source_system_sync
from app.unity_catalog.connector.client import UnityCatalogRestClient
from app.unity_catalog.sync.concurrency import process_catalog
from app.unity_catalog.sync.staging_model import (
    StagedCatalogWork,
    StagedObservation,
    StagedPage,
    StagedPopulation,
)
from app.unity_catalog.sync.staging_store import StagingStore
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    item,
    provider,
)
from tests.core.logging_test_helpers import (
    metadata_fixture_arguments,
    production_tls_environment,
)
from tests.core.test_outbound_tls import make_test_tls_context
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_concurrency import run_workers
from tests.source_systems.test_unity_scan_benchmark_mysql import inventory


@pytest.fixture(autouse=True)
def concurrent(monkeypatch):
    # Every test is isolated from the retained public benchmark and exercises the staged child scheduler.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "true")
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_MODE", "verify")
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_MODE", "bulk")
    monkeypatch.setenv("UNITY_STAGING_PROVIDER_REQUESTS_PER_SECOND", "1000")
    monkeypatch.setenv("UNITY_STAGING_DISCOVERY_QUANTUM_SECONDS", "5")
    monkeypatch.setenv("UNITY_STAGING_DISCOVERY_QUANTUM_BYTES", "67108864")


@pytest.fixture(autouse=True)
def release_fixture_work(world):
    # Partial-quantum tests leave resumable work; cancel it before the next Source uses the module-owned queue.
    from app.source_systems.model import SourceSystemSyncRun
    from app.source_systems.progress import cancel_scan

    yield
    db, _, admin, _, _ = world
    db.rollback()
    assert db.scalar(text("SELECT current_schema()")).startswith("marketplace_fixture_")
    rows = db.execute(
        select(SourceSystemSyncRun.source_system_id, SourceSystemSyncRun.id).where(
            SourceSystemSyncRun.status.in_(("queued", "running"))
        )
    ).all()
    db.rollback()
    for source_id, run_id in rows:
        cancel_scan(source_id, run_id, db, admin)


def children_ready(world, requested_scope=None):
    # Only the existing coordinator enumerates roots; child claims reuse its accepted descriptors and policy.
    db, factory, _, source, _ = world
    run = enqueue_source_sync(source, db, requested_scope=requested_scope)
    run_id = run.id
    db.commit()
    for _ in range(10):
        result = run_source_system_sync(run_id, session_factory=factory)
        assert result.status != "failed", (result.error_code, result.error_message)
        db.rollback()
        ready = db.scalar(
            select(func.count())
            .select_from(StagedCatalogWork)
            .where(StagedCatalogWork.run_id == run_id)
        )
        db.rollback()
        if ready:
            return run_id
    raise AssertionError("Catalog work was not scheduled")


@pytest.mark.parametrize(
    "limits,expected,pages",
    [
        ({"PAGES": "3"}, "pages", 3),
        ({"PAGES": "10", "SECONDS": "0.05"}, "time", 1),
        ({"PAGES": "10", "BYTES": "1024"}, "bytes", 1),
    ],
)
def test_limits_keep_independent_pages_and_revoke_released_attempt(
    world, monkeypatch, caplog, limits, expected, pages
):
    # Each boundary leaves committed receipts and an eligible checkpoint, never a transaction spanning several HTTP calls.
    from app.unity_catalog.sync import concurrency as unity_concurrency

    for key, value in limits.items():
        monkeypatch.setenv("UNITY_STAGING_DISCOVERY_QUANTUM_" + key, value)
    caplog.set_level(logging.INFO, logger="app.source_systems.telemetry")
    held = []
    original_claim = unity_concurrency.claim

    def claim(*args):
        # Capture the real attempt so a delayed writer can be rejected after its normal handoff.
        lease = original_claim(*args)
        if lease is not None:
            held.append(lease)
        return lease

    monkeypatch.setattr(unity_concurrency, "claim", claim)
    with provider(world) as state:
        state["catalogs"] = ["main"]
        state["rows"].extend(item("more" + str(i), "ID" + str(i)) for i in range(20))
        if expected == "time":
            cast(dict[str, object], state)["before_request"] = lambda _: sleep(0.08)
        run_id = children_ready(world)
        db, factory = world[:2]
        before = db.scalar(
            select(func.count())
            .select_from(StagedPage)
            .where(StagedPage.run_id == run_id)
        )
        db.rollback()
        assert process_catalog(
            factory,
            JobSettings(unity_discovery_mode="staged", stale_run_seconds=60),
            lambda: False,
        )
        db.expire_all()
        child = db.scalar(
            select(StagedCatalogWork).where(StagedCatalogWork.run_id == run_id)
        )
        assert child is not None and child.status == "queued" and child.token is None
        assert (
            db.scalar(
                select(func.count())
                .select_from(StagedPage)
                .where(StagedPage.run_id == run_id)
            )
            == before + pages
        )
        db.rollback()
        with factory() as delayed, delayed.begin(), pytest.raises(LeaseLost):
            fenced_run(delayed, held[0])
        summaries = [
            r.scan_telemetry
            for r in caplog.records
            if hasattr(r, "scan_telemetry")
            and r.scan_telemetry["coordination"].get("quantum_count")
        ]
        summary = summaries[-1]
        assert summary["coordination"]["quantum_yield_" + expected] == 1
        assert summary["coordination"]["quantum_pages"] == pages
        assert summary["coordination"]["catalog_preparations"] == 1
        assert summary["phases"]["preparation"]["calls"] == 1
        assert summary["coordination"]["quantum_payload_bytes"] > 0


def test_transport_and_preparation_reused_without_connection_across_http(
    world, monkeypatch
):
    # The foreground returns every connection before quota sleep and HTTP, while keeping one transport per claim.
    monkeypatch.setenv("UNITY_STAGING_DISCOVERY_QUANTUM_PAGES", "5")
    monkeypatch.setenv("UNITY_STAGING_PROVIDER_REQUESTS_PER_SECOND", "2")
    engine = world[1].kw["bind"]
    owned = defaultdict(int)
    clients = []
    initialized = []
    read, initialize = UnityCatalogRestClient.read_page, StagingStore.initialize
    from app.unity_catalog.sync import concurrency as unity_concurrency

    quota_sleep = unity_concurrency.sleep

    def wait(delay):
        # Waiting for a shared reservation must not keep a foreground connection checked out either.
        assert owned[get_ident()] == 0
        quota_sleep(delay)

    monkeypatch.setattr(unity_concurrency, "sleep", wait)

    def checkout(*_):
        # Thread ownership distinguishes legitimate independent heartbeat transactions.
        owned[get_ident()] += 1

    def checkin(*_):
        # A page has released its connection before another request can begin.
        owned[get_ident()] -= 1

    def read_page(client, *args, **kwargs):
        # Repeated requests use the same connector pool without an open foreground database transaction.
        assert owned[get_ident()] == 0
        clients.append(id(client._transport))
        return read(client, *args, **kwargs)

    def init(store):
        # Initialization validates the prepared immutable inputs just once for this claim.
        initialized.append(store.context.lease.child_id)
        return initialize(store)

    with provider(world) as state:
        state["catalogs"] = ["main"]
        state["rows"].extend(item("more" + str(i), "ID" + str(i)) for i in range(12))
        children_ready(world)
        monkeypatch.setattr(UnityCatalogRestClient, "read_page", read_page)
        monkeypatch.setattr(StagingStore, "initialize", init)
        event.listen(engine, "checkout", checkout)
        event.listen(engine, "checkin", checkin)
        try:
            assert process_catalog(
                world[1],
                JobSettings(unity_discovery_mode="staged", stale_run_seconds=60),
                lambda: False,
            )
        finally:
            event.remove(engine, "checkout", checkout)
            event.remove(engine, "checkin", checkin)
        assert len(clients) == 5 and len(set(clients)) == 1
        assert len(initialized) == 1


def test_real_process_quantum_equivalence_and_claim_reduction(world, monkeypatch):
    # Three physical workers produce identical stable identities, provider facts, governance and coverage at 1/5/10 pages.
    with provider(world) as state:
        state["catalogs"] = ["main", "secondary", "third"]
        state["rows"].extend(item("more" + str(i), "ID" + str(i)) for i in range(20))
        state["rows"].extend(
            [
                item("small", "S", catalog="secondary"),
                item("last", "T", catalog="third"),
            ]
        )
        monkeypatch.setenv("UNITY_STAGING_DISCOVERY_QUANTUM_PAGES", "1")
        run_workers(world, 3)
        identifiers = {a.external_id: a.id for a in assets(world)}
        baseline = inventory(world)
        observations = None
        counts = []
        for pages in [1, 5, 10]:
            monkeypatch.setenv("UNITY_STAGING_DISCOVERY_QUANTUM_PAGES", str(pages))
            run, _ = run_workers(world, 3)
            assert identifiers == {a.external_id: a.id for a in assets(world)}
            assert inventory(world) == baseline
            rows = (
                world[0]
                .execute(
                    select(
                        StagedObservation.provider_identity,
                        StagedObservation.locator,
                        StagedObservation.payload_hash,
                    )
                    .where(StagedObservation.run_id == run.id)
                    .order_by(StagedObservation.locator)
                )
                .all()
            )
            assert observations is None or rows == observations
            observations = rows
            counts.append(
                world[0].scalar(
                    select(func.sum(StagedCatalogWork.attempt)).where(
                        StagedCatalogWork.run_id == run.id
                    )
                )
            )
            assert (
                run.assets_created
                == run.assets_updated
                == run.assets_marked_missing
                == 0
            )
        assert counts[0] > counts[1] >= counts[2]


@pytest.mark.parametrize(
    "settings",
    [
        {"discovery_quantum_seconds": 0},
        {"discovery_quantum_seconds": float("inf")},
        {"discovery_quantum_bytes": 0},
        {"discovery_quantum_pages": 21},
    ],
)
def test_invalid_quantum_budgets_rejected(settings):
    # Invalid operator budgets cannot create unbounded or non-progressing claims.
    with pytest.raises(ValidationError):
        UnityStagingSettings(**settings)


def test_new_source_coordinator_and_small_catalog_cannot_starve(world, monkeypatch):
    # One physical worker must dispatch a newly queued source while an existing catalog still has many pages.
    from urllib.parse import parse_qs, urlsplit

    from app.source_systems.model import SourceSystem, SourceSystemConnection
    from tests.connectors.unity_catalog.test_unity_catalog_views_mysql import configure
    from tests.source_systems.test_unity_concurrency import workers

    monkeypatch.setenv("UNITY_STAGING_DISCOVERY_QUANTUM_PAGES", "5")
    for key in ("GLOBAL", "SOURCE", "RUN"):
        monkeypatch.setenv("UNITY_STAGING_DISCOVERY_" + key + "_LIMIT", "1")
    db, factory, admin, first, domains = world
    with provider(world) as state:
        state["rows"].extend(item("large" + str(i), "ID" + str(i)) for i in range(30))
        state["rows"].append(item("tiny", "SMALL", catalog="secondary"))
        run_id = children_ready(world, {"catalogs": ["main"]})
        original = db.scalar(
            select(SourceSystemConnection).where(
                SourceSystemConnection.source_system_id == first.id
            )
        )
        second = SourceSystem(
            code=first.code + "_fair",
            name="Fair queued source",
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
        other = enqueue_source_sync(
            second, db, requested_scope={"catalogs": ["secondary"]}
        )
        db.commit()
        processes = workers(world, run_id, 1)
        try:
            processes[0].wait(timeout=90)
            assert processes[0].returncode == 0, (
                processes[0].stderr.read().decode()
                if processes[0].stderr is not None
                else ""
            )
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                process.wait()
        paths = [
            parse_qs(urlsplit(path).query).get("catalog_name", [""])[0]
            for path in state["requests"]
            if "/tables?" in path
        ]
        assert paths.index("secondary") < max(
            i for i, name in enumerate(paths) if name == "main"
        )
        db.expire_all()
        assert db.get_one(type(other), other.id).status == "succeeded"


def test_shutdown_during_http_yields_without_failing_parent(world, monkeypatch, caplog):
    # A stopping worker preserves its last page and returns its child to the queue instead of failing the scan.
    from threading import Event

    from app.source_systems.model import SourceSystemSyncRun

    monkeypatch.setenv("UNITY_STAGING_DISCOVERY_QUANTUM_PAGES", "10")
    caplog.set_level(logging.INFO, logger="app.source_systems.telemetry")
    stopped = Event()
    with provider(world) as state:
        state["catalogs"] = ["main"]
        run_id = children_ready(world)
        cast(dict[str, object], state)["before_request"] = lambda _: stopped.set()
        started = monotonic()
        assert process_catalog(
            world[1],
            JobSettings(unity_discovery_mode="staged", stale_run_seconds=60),
            stopped.is_set,
        )
        assert stopped.is_set() and monotonic() - started < 2
        db = world[0]
        db.expire_all()
        assert db.get_one(SourceSystemSyncRun, run_id).status == "queued"
        child = db.scalar(
            select(StagedCatalogWork).where(StagedCatalogWork.run_id == run_id)
        )
        assert child is not None and child.status == "queued" and child.token is None
        assert any(
            getattr(record, "scan_telemetry", {})
            .get("coordination", {})
            .get("quantum_yield_cancelled")
            == 1
            for record in caplog.records
        )


def test_lost_page_acknowledgement_resumes_from_receipt(world, monkeypatch):
    # An uncertain outcome ends the attempt; recovery reads the committed checkpoint before requesting more metadata.
    from datetime import timedelta

    from sqlalchemy import update
    from sqlalchemy.exc import DBAPIError

    from app.source_systems.model import SourceSystemSyncRun
    from tests.source_systems.test_unity_concurrency import workers

    monkeypatch.setenv("UNITY_STAGING_DISCOVERY_QUANTUM_PAGES", "10")
    original, lost = StagingStore.commit_page, False

    def commit(store, checkpoint, *args, **kwargs):
        # Only the acknowledgement is lost; the page, observation counters and continuation already committed together.
        nonlocal lost
        size = original(store, checkpoint, *args, **kwargs)
        if store.context.lease.child_id is not None and not lost:
            lost = True
            raise DBAPIError(
                "synthetic lost acknowledgement",
                None,
                ConnectionError(),
                connection_invalidated=True,
            )
        return size

    with provider(world) as state:
        state["catalogs"] = ["main"]
        run_id = children_ready(world)
        monkeypatch.setattr(StagingStore, "commit_page", commit)
        assert process_catalog(
            world[1],
            JobSettings(unity_discovery_mode="staged", stale_run_seconds=60),
            lambda: False,
        )
        assert lost
        db = world[0]
        db.execute(
            update(StagedCatalogWork)
            .where(StagedCatalogWork.run_id == run_id)
            .values(
                lease_expires_at=func.timezone("UTC", func.clock_timestamp())
                - timedelta(seconds=1)
            )
        )
        db.commit()
        processes = workers(world, run_id, 3)
        try:
            for process in processes:
                process.wait(timeout=60)
                assert process.returncode == 0, (
                    process.stderr.read().decode() if process.stderr is not None else ""
                )
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                process.wait()
        db.expire_all()
        result = db.get_one(SourceSystemSyncRun, run_id)
        assert result.status == "succeeded"
        schema_requests = [p for p in state["requests"] if "/schemas?" in p]
        # The fixture has sales and moved schema pages; neither committed continuation is fetched twice.
        assert len(schema_requests) == len(set(schema_requests)) == 2
        assert result.assets_discovered == len(assets(world))
        assert (
            db.scalar(
                select(func.count())
                .select_from(StagedObservation)
                .where(StagedObservation.run_id == run_id)
            )
            == result.assets_discovered
        )


@pytest.mark.parametrize("after_commit", [False, True])
def test_process_crash_inside_multi_page_claim_preserves_page_boundaries(
    world, monkeypatch, tmp_path, after_commit
):
    # Kill an interpreter at the second table page; earlier pages must already be durable independently.
    import os
    import subprocess
    import sys
    from datetime import timedelta

    from sqlalchemy import update

    from app.source_systems.model import SourceSystemSyncRun
    from tests.source_systems.test_unity_concurrency import WORKER, workers

    monkeypatch.setenv("UNITY_STAGING_DISCOVERY_QUANTUM_PAGES", "10")
    with provider(world) as state:
        state["catalogs"] = ["main"]
        state["rows"].extend(item("more" + str(i), "ID" + str(i)) for i in range(6))
        run_id = children_ready(world)
        db = world[0]
        schema = db.scalar(text("SELECT current_schema()"))
        db.rollback()
        marker = tmp_path / "crash"
        inject = """
from pathlib import Path
from app.unity_catalog.sync.staging_store import StagingStore
original=StagingStore.commit_page
def crash(store, checkpoint, *args, **kwargs):
    if checkpoint.operation=='tables' and checkpoint.ordinal==1:
        if os.environ['AFTER_COMMIT']=='1':original(store,checkpoint,*args,**kwargs)
        Path(sys.argv[2]).write_text('page boundary')
        os._exit(72)
    return original(store,checkpoint,*args,**kwargs)
StagingStore.commit_page=crash
"""
        code = WORKER.replace("for _ in range(500):", inject + "\nfor _ in range(500):")
        env = dict(
            os.environ,
            PGOPTIONS=f"-csearch_path={schema}",
            AFTER_COMMIT="1" if after_commit else "0",
        )
        process = subprocess.Popen(
            [sys.executable, "-c", code, str(run_id), str(marker)],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        try:
            process.wait(timeout=30)
            assert process.returncode == 72 and marker.exists(), (
                process.stderr.read().decode() if process.stderr is not None else ""
            )
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
        db.expire_all()
        committed = dict(
            db.execute(
                select(StagedPopulation.operation, func.count())
                .join(StagedPage, StagedPage.population_id == StagedPopulation.id)
                .where(StagedPage.run_id == run_id)
                .group_by(StagedPopulation.operation)
            ).all()
        )
        assert committed == {
            "catalogs": 1,
            "schemas": 2,
            "tables": 1 + int(after_commit),
        }
        assert not assets(world)
        db.execute(
            update(StagedCatalogWork)
            .where(StagedCatalogWork.run_id == run_id)
            .values(
                lease_expires_at=func.timezone("UTC", func.clock_timestamp())
                - timedelta(seconds=1)
            )
        )
        db.commit()
        recovered = workers(world, run_id, 3)
        try:
            for worker in recovered:
                worker.wait(timeout=60)
                assert worker.returncode == 0, (
                    worker.stderr.read().decode() if worker.stderr is not None else ""
                )
        finally:
            for worker in recovered:
                if worker.poll() is None:
                    worker.kill()
                worker.wait()
        db.expire_all()
        result = db.get_one(SourceSystemSyncRun, run_id)
        assert result.status == "succeeded"
        expected = 3 + sum(1 + len(row["columns"]) for row in state["rows"])
        assert result.assets_discovered == len(assets(world)) == expected
        baseline = inventory(world)
        repeated, _ = run_workers(world, 3)
        assert repeated.assets_unchanged == expected
        assert inventory(world) == baseline


def test_quantum_report_uses_logs_without_inventing_historical_pages():
    # Older reports retain unavailable quantum evidence; new bounded logs expose actual yields and setup reuse.
    from app.source_systems.benchmark_reporting import discovery_quanta

    assert discovery_quanta({})["pages_per_claim"] is None
    report = discovery_quanta(
        {
            "log_operations": {
                "run_roles": {
                    "scanner": {
                        "coordination": {
                            "catalog_claims": 2,
                            "catalog_preparations": 2,
                            "quantum_pages": 9,
                            "quantum_page_count_5": 1,
                            "quantum_page_count_4": 1,
                            "quantum_yield_pages": 1,
                            "quantum_yield_completed": 1,
                        }
                    }
                }
            }
        }
    )
    assert report["pages_per_claim"] == 4.5
    assert report["yield_reasons"] == {"pages": 1, "completed": 1}
    assert report["cancellation_detection_to_cleanup_seconds"] is None


def test_quantum_limits_are_pinned_until_the_next_run(world, monkeypatch):
    # A resumed run keeps its accepted work budgets even if another worker starts with different operator defaults.
    from app.connectors import create_default_registry
    from app.core.config import unity_staging_settings
    from app.source_systems.sync_service import prepare_scan
    from tests.source_systems.test_unity_coordination import claimed

    assert UnityStagingSettings().discovery_quantum_pages == 20
    monkeypatch.setenv("UNITY_STAGING_DISCOVERY_QUANTUM_PAGES", "5")
    monkeypatch.setenv("UNITY_STAGING_DISCOVERY_QUANTUM_SECONDS", "0.2")
    monkeypatch.setenv("UNITY_STAGING_DISCOVERY_QUANTUM_BYTES", "1024")
    with provider(world):
        run_id, lease, factory = claimed(world)
        monkeypatch.setenv("UNITY_STAGING_DISCOVERY_QUANTUM_PAGES", "10")
        monkeypatch.setenv("UNITY_STAGING_DISCOVERY_QUANTUM_SECONDS", "5")
        monkeypatch.setenv("UNITY_STAGING_DISCOVERY_QUANTUM_BYTES", "67108864")
        context, connector = prepare_scan(
            run_id,
            lease=lease,
            session_factory=factory,
            registry=create_default_registry(),
            settings=JobSettings(unity_discovery_mode="staged", stale_run_seconds=60),
        )
        try:
            store = StagingStore(context, factory, unity_staging_settings())
            assert store.settings.discovery_quantum_pages == 5
            assert store.settings.discovery_quantum_seconds == 0.2
            assert store.settings.discovery_quantum_bytes == 1024
        finally:
            connector.close()


@contextmanager
def production_provider(world, monkeypatch, tmp_path):
    # Production process probes use a real trusted HTTPS source while retaining the ordinary scanner path.
    from http.server import BaseHTTPRequestHandler

    from app.source_systems.model import SourceSystemConnection

    tls, root_ca = make_test_tls_context(tmp_path)
    monkeypatch.setenv("EXTRA_CA_CERTS", str(root_ca))
    with provider(world, tls=tls) as state:

        def empty_tags(handler: BaseHTTPRequestHandler) -> bool:
            # This HTTPS source explicitly enumerates an empty tag population rather than omitting that API.
            if not handler.path.startswith(
                "/api/2.1/unity-catalog/entity-tag-assignments/"
            ):
                return False
            handler.send_response(200)
            handler.send_header("Content-Type", "application/json")
            handler.end_headers()
            handler.wfile.write(b'{"tag_assignments":[]}')
            return True

        cast(dict[str, object], state)["respond"] = empty_tags
        db, _, _, source, _ = world
        connection = db.scalar(
            select(SourceSystemConnection).where(
                SourceSystemConnection.source_system_id == source.id
            )
        )
        assert connection is not None
        connection.ssl_mode = "required"
        connection.connection_options_json = {
            **(connection.connection_options_json or {}),
            "protocol": "https",
        }
        db.commit()
        yield state


@pytest.mark.parametrize("historical", [False, True])
def test_catalog_cli_restarts_keep_parent_correlation(
    world, monkeypatch, historical, tmp_path
):
    # Run two separate worker processes against successive quanta of the same durable parent.
    import json
    import os
    import subprocess
    import sys
    from uuid import uuid5

    from app.source_systems.model import SourceSystemSyncRun
    from app.source_systems.scan_logging import HISTORICAL_SCAN_NAMESPACE

    monkeypatch.setenv("UNITY_STAGING_DISCOVERY_QUANTUM_PAGES", "1")
    with production_provider(world, monkeypatch, tmp_path) as state:
        state["rows"].extend(item(f"page_{i}", f"ID_{i}") for i in range(4))
        run_id = children_ready(world)
        db = world[0]
        run = db.get_one(SourceSystemSyncRun, run_id)
        expected = run.log_correlation_id
        assert expected is not None
        if historical:
            run.log_correlation_id = None
            expected = uuid5(HISTORICAL_SCAN_NAMESPACE, str(run_id)).hex
        schema = db.scalar(text("SELECT current_schema()"))
        assert schema.startswith("marketplace_fixture_")
        db.commit()
        workers = set()
        for _ in range(2):
            result = subprocess.run(
                [
                    sys.executable,
                    *metadata_fixture_arguments("scripts.sync_worker", "--once"),
                ],
                env={
                    **os.environ,
                    "ENV": "PRODUCTION",
                    **production_tls_environment(),
                    "SOURCE_EGRESS_ALLOWLIST": json.dumps(
                        [
                            "localhost:"
                            + os.environ["UNITY_CATALOG_HTTP_AUTHORITATIVE_OSS_PORT"]
                        ]
                    ),
                    "PGOPTIONS": f"-c search_path={schema}",
                },
                capture_output=True,
                text=True,
                check=True,
                timeout=30,
            )
            rows = [json.loads(line) for line in result.stdout.splitlines()]
            child_rows = [
                row
                for row in rows
                if row["event"] == "scan_telemetry"
                and row.get("catalog_work_id") is not None
            ]
            assert child_rows
            for row in child_rows:
                assert (
                    row["scan_job_id"] == run_id and row["correlation_id"] == expected
                )
                workers.add(row["worker_id"])
        db.expire_all()
        assert db.get_one(SourceSystemSyncRun, run_id).log_correlation_id == (
            None if historical else expected
        )
        assert len(workers) == 2


def test_dedicated_pool_forwards_staged_scan_as_complete_json(
    world, monkeypatch, tmp_path
):
    # Run the real pool and three metadata processes against the fixture's isolated queue.
    import json
    import os
    import subprocess
    import sys
    from time import monotonic

    from app.source_systems.model import SourceSystemSyncRun

    monkeypatch.setenv("UNITY_STAGING_DISCOVERY_QUANTUM_PAGES", "1")
    with production_provider(world, monkeypatch, tmp_path) as state:
        state["rows"].extend(item(f"page_{i}", f"ID_{i}") for i in range(4))
        run_id = children_ready(world)
        db = world[0]
        correlation_id = db.get_one(SourceSystemSyncRun, run_id).log_correlation_id
        assert correlation_id is not None
        schema = db.scalar(text("SELECT current_schema()"))
        assert schema.startswith("marketplace_fixture_")
        db.rollback()
        output = tmp_path / "pool.jsonl"
        with (
            output.open("wb") as stream,
            subprocess.Popen(
                [sys.executable, *metadata_fixture_arguments("scripts.sync_workers")],
                env={
                    **os.environ,
                    "ENV": "PRODUCTION",
                    **production_tls_environment(),
                    "SOURCE_EGRESS_ALLOWLIST": json.dumps(
                        [
                            "localhost:"
                            + os.environ["UNITY_CATALOG_HTTP_AUTHORITATIVE_OSS_PORT"]
                        ]
                    ),
                    "PGOPTIONS": f"-c search_path={schema}",
                    "SYNC_WORKER_PROCESSES": "3",
                    "SYNC_WORKER_POLL_SECONDS": "0.1",
                    "SYNC_UNITY_DISCOVERY_MODE": "staged",
                    # Process lifecycle records are diagnostics; opt in while checking their JSON forwarding.
                    "LOG_LEVEL": "DEBUG",
                },
                stdout=stream,
            ) as pool,
        ):
            try:
                deadline = monotonic() + 30
                while True:
                    status = db.get_one(SourceSystemSyncRun, run_id).status
                    db.rollback()
                    if status == "succeeded":
                        break
                    assert status in {"queued", "running"} and pool.poll() is None
                    assert monotonic() < deadline, status
                    sleep(0.1)
            finally:
                if pool.poll() is None:
                    pool.terminate()
                    try:
                        pool.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        pool.kill()
                        raise
            assert pool.returncode == 0

        rows = [json.loads(line) for line in output.read_text().splitlines()]
        assert sum(row["event"] == "process_started" for row in rows) == 3
        assert sum(row["event"] == "process_stopped" for row in rows) == 3
        run_rows = [row for row in rows if row.get("scan_job_id") == run_id]
        assert run_rows and all(
            row["correlation_id"] == correlation_id for row in run_rows
        )
        assert any(row.get("catalog_work_id") is not None for row in run_rows)
        assert sum(row["event"] == "scan.completed" for row in run_rows) == 1
