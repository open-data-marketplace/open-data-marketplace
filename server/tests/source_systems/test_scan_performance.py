"""Real PostgreSQL telemetry persistence and conservative comparison contracts."""

import json
from time import sleep

import httpx2 as httpx
import pytest
from pydantic import JsonValue, ValidationError
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError

from app.audit.scan_activity import scan_session
from app.source_systems.benchmark_reporting import analyze_run, comparable
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.scan_performance import pin_configuration, read_performance
from app.source_systems.telemetry import ScanTelemetry, measure_scan
from app.source_systems.telemetry_model import ScanTelemetryRecord
from app.source_systems.telemetry_store import TelemetryCollector
from app.unity_catalog.configuration import UnityCatalogConnectionOptions
from tests.connectors.unity_catalog.test_unity_identity_mysql import provider
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


@pytest.mark.parametrize("rate", [0, -1, 1001, float("inf"), float("nan"), True])
def test_request_rate_validation(rate):
    # Invalid limits cannot become permissive defaults or unbounded provider pressure.
    with pytest.raises(ValidationError):
        UnityCatalogConnectionOptions(request_starts_per_second=rate)


def test_configuration_pins_and_database_rejects_mutation(world, monkeypatch):
    # Queued source limits and operator defaults remain predictable across resumed worker processes.
    db, _, _, source, _ = world
    monkeypatch.setenv("UNITY_STAGING_PROVIDER_REQUESTS_PER_SECOND", "25")
    with provider(world):
        run = enqueue_source_sync(source, db)
        db.commit()
        assert run.performance_settings is not None
        assert run.performance_settings["request_rate"] == 25
        assert run.performance_settings["native_schema_batch_size"] == 20
        assert run.performance_settings["defer_column_writes"] is True
        assert run.performance_settings["quantum_pages"] == 20
        assert run.performance_settings["quantum_seconds"] == 20
        monkeypatch.setenv("UNITY_STAGING_PROVIDER_REQUESTS_PER_SECOND", "50")
        monkeypatch.setenv("UNITY_STAGING_NATIVE_SCHEMA_BATCH_SIZE", "0")
        monkeypatch.setenv("UNITY_STAGING_DEFER_COLUMN_WRITES", "false")
        monkeypatch.setenv("UNITY_STAGING_DISCOVERY_QUANTUM_PAGES", "5")
        monkeypatch.setenv("UNITY_STAGING_DISCOVERY_QUANTUM_SECONDS", "5")
        pin_configuration(db, run)
        assert run.performance_settings is not None
        assert run.performance_settings["request_rate"] == 25
        assert run.performance_settings["native_schema_batch_size"] == 20
        assert run.performance_settings["defer_column_writes"] is True
        assert run.performance_settings["quantum_pages"] == 20
        assert run.performance_settings["quantum_seconds"] == 20
        run.performance_settings = {**run.performance_settings, "request_rate": 50}
        with pytest.raises(DBAPIError, match="immutable"):
            db.commit()
        db.rollback()


def test_cumulative_delivery_recovery_and_authorized_summary(world, tmp_path):
    # Replacing one producer snapshot cannot inflate SQL/requests after an uncertain acknowledgement.
    db, factory, admin, source, _ = world
    with provider(world):
        run = enqueue_source_sync(source, db)
        db.commit()
        collector = TelemetryCollector()
        measurement = ScanTelemetry(run.id)
        collector.begin(measurement)
        measurement.database.update(queries=7, commits=2, commit_seconds=0.01)
        measurement.coordination.update(
            quota_wait_inclusive_seconds=0.1, provider_cooldown_seconds=0.04
        )
        measurement.remote("tables", 200, 50, 0.02, retry=False)
        collector.flush(lambda: scan_session(factory))
        measurement.database["queries"] += 3
        collector.finish(measurement)
        collector.flush(lambda: scan_session(factory))
        collector.dirty.add(run.id)  # Simulate a lost writer acknowledgement.
        collector.flush(lambda: scan_session(factory))
        db.expire_all()
        assert db.scalar(select(func.count()).select_from(ScanTelemetryRecord)) == 1
        summary = read_performance(db, db.get_one(SourceSystemSyncRun, run.id))
        assert summary.sql_executions == 10 and summary.commits == 2
        assert summary.requests == 1 and summary.response_bytes == 50
        assert summary.quota_seconds == 0.1 and summary.cooldown_seconds == 0.04
        assert summary.http_seconds == 0.02
        assert summary.elapsed_seconds is not None
        assert summary.execution_seconds is None
        assert summary.settings is not None
        assert summary.settings["burst"] == 1
        from app.source_systems.progress import read_progress

        progress = read_progress(source.id, run.id, db, admin)
        assert progress.performance is not None
        assert progress.performance.requests == 1
        validity = tmp_path / "validity.json"
        validity.write_text(json.dumps({"passed": True}))
        report = analyze_run(
            db,
            run.id,
            tmp_path,
            dataset="fixed",
            scenario="unchanged",
            validity=validity,
        )
        result = json.loads(report.read_text())
        assert result["validity"]["status"] == "passed"
        assert (
            result["comparisons"]["original_comparable_baseline"]["available"] is False
        )
        assert report.with_suffix(".md").exists()


def test_delivery_failure_does_not_change_correctness(world):
    # Diagnostic database failure leaves a retryable buffer, never an application receipt or Asset side effect.
    db, factory, _, source, _ = world
    with provider(world):
        run = enqueue_source_sync(source, db)
        db.commit()
        collector = TelemetryCollector()
        measurement = ScanTelemetry(run.id)
        collector.begin(measurement)
        measurement.database["queries"] = 1
        collector.finish(measurement)

        def broken():
            # Failure is isolated to the telemetry transaction.
            raise RuntimeError("synthetic database unavailable")

        collector.flush(broken)
        assert run.id in collector.dirty
        collector.flush(lambda: scan_session(factory))
        assert db.get_one(SourceSystemSyncRun, run.id).assets_discovered == 0
        assert read_performance(db, run).sql_executions == 1


def test_old_reports_are_unavailable_not_comparable():
    # Legacy artifacts remain parseable but absent workload/configuration evidence prevents a fabricated comparison.
    assert "dataset unavailable" in comparable({}, {})
    manifest = {
        "dataset": "fixture",
        "scenario": "unchanged",
        "scope_digest": "a",
        "policy_digest": "b",
        "lineage_digest": "c",
        "configuration": {"request_rate": 10},
    }
    assert comparable({"manifest": manifest}, {"manifest": manifest}) == []
    altered = {**manifest, "configuration": {"request_rate": 25}}
    assert comparable({"manifest": manifest}, {"manifest": altered}) == [
        "configuration.request_rate differs"
    ]


def test_wait_precedes_http_and_cooldown_coordination_is_not_http():
    # The actual transport begins only after quota permission; shared cooldown DB work is outside HTTP timing.
    from app.unity_catalog.connector.client import UnityCatalogRestClient

    sequence = []

    def transport(request):
        sequence.append("http")
        return httpx.Response(200, json={"catalogs": []})

    client = UnityCatalogRestClient(
        "localhost",
        8080,
        "",
        protocol="http",
        authentication="none",
        timeout_seconds=2,
        transport=httpx.MockTransport(transport),
    )

    def gate(deadline):
        sequence.append("quota")
        sleep(0.04)

    client.before_request = gate
    with measure_scan(0) as measurement:
        client.read_page("catalogs")
    client.close()
    assert sequence == ["quota", "http"]
    assert measurement.requests["catalogs"].seconds < 0.04
    assert sum(measurement.requests["catalogs"].latency_buckets.values()) == 1


def test_selected_scope_is_pinned_before_enqueue_flush(world):
    # Case-distinct selections cannot be reported as identical workloads through the external-application enqueue seam.
    from app.source_systems.scan_performance import digest

    db, _, _, source, _ = world
    with provider(world):
        scope: dict[str, JsonValue] = {"catalogs": ["ExactCase"]}
        run = enqueue_source_sync(source, db, requested_scope=scope)
        db.commit()
        assert run.performance_settings is not None
        from app.connectors.models import DiscoveryScope

        # Queue acceptance materializes discovery defaults; compare the independent DTO contract while preserving case.
        expected = DiscoveryScope(catalogs=("ExactCase",)).model_dump(mode="json")
        assert run.scope_json == expected
        assert run.performance_settings["scope_digest"] == digest(expected)
        assert run.performance_settings["scope_digest"] != digest(
            DiscoveryScope(catalogs=("exactcase",)).model_dump(mode="json")
        )


def test_listener_registration_does_not_multiply_sql(world):
    # Reinstalling the same module hook preserves exactly one SQL execution measurement.
    from sqlalchemy import Engine

    from app.source_systems.telemetry import _before_statement, listen_once

    db = world[0]
    listen_once(Engine, "before_cursor_execute")(_before_statement)
    listen_once(Engine, "before_cursor_execute")(_before_statement)
    with measure_scan(0) as metrics:
        db.execute(text("SELECT 1"))
    assert metrics.database["queries"] == 1


def test_resuming_terminal_run_keeps_prior_producer_evidence(world):
    # Reusing a warm worker after terminal retention must append a new segment, not erase the failed attempt's costs.
    db, factory, _, source, _ = world
    with provider(world):
        run = enqueue_source_sync(source, db)
        db.commit()
        sink = TelemetryCollector()
        first = ScanTelemetry(run.id)
        sink.begin(first)
        first.database["queries"] = 7
        sink.finish(first)
        run.status = "failed"
        db.commit()
        sink.flush(lambda: scan_session(factory))
        assert run.id not in sink.completed
        run.status = "queued"
        db.commit()
        resumed = ScanTelemetry(run.id)
        sink.begin(resumed)
        resumed.database["queries"] = 3
        sink.finish(resumed)
        sink.flush(lambda: scan_session(factory))
        assert (
            db.scalar(
                select(func.count())
                .select_from(ScanTelemetryRecord)
                .where(ScanTelemetryRecord.run_id == run.id)
            )
            == 2
        )
        assert read_performance(db, run).sql_executions == 10


def test_staged_digest_ignores_receipt_ids_but_keeps_semantic_claims(
    world, monkeypatch
):
    # Independent unchanged scans have new receipt IDs; provider fingerprints and stable Asset targets must remain identical.
    from scripts.benchmark_unity import staged_digest
    from tests.connectors.unity_catalog.test_unity_identity_mysql import scan

    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_MODE", "verify")
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_MODE", "bulk")
    with provider(world):
        scan(world)
        reference = scan(world)
        repeated = scan(world)
        first, second = staged_digest(reference.id), staged_digest(repeated.id)
        assert first["rows"] > 0
        assert first == second
        db = world[0]
        keys = [
            db.scalar(
                text("SELECT min(key) FROM source_staged_change WHERE run_id=:run"),
                {"run": run.id},
            )
            for run in [reference, repeated]
        ]
        assert keys[0] != keys[1]


def test_null_legacy_reports_remain_readable(tmp_path):
    # Missing legacy settings/manifests remain unavailable and cannot break the next suite's analysis.
    from app.source_systems.benchmark_reporting import suite_report

    assert "dataset unavailable" in comparable({"manifest": None}, {})
    (tmp_path / "run-1.json").write_text(
        json.dumps(
            {
                "run_id": 1,
                "status": "succeeded",
                "validity": {"status": "passed"},
                "performance": {"settings": None, "elapsed_seconds": None},
            }
        )
    )
    suite_report(tmp_path, 1, 2)
    result = json.loads((tmp_path / "suite.json").read_text())
    assert result["suite_elapsed_seconds"] == 1
    assert result["controlled_rate_groups"] == {}


def test_log_attribution_separates_writer_and_keeps_unknown_legacy(tmp_path):
    # Sanitized numeric log ingestion never copies unrelated log text or SQL parameters.
    from app.source_systems.benchmark_telemetry import capture_logs

    rows = [
        {
            "run_id": 5,
            "role": "scanner",
            "captured_at": "2026-11-14T10:00:00+00:00",
            "database": {"queries": 3, "commits": 1},
            "secret": "must-not-copy",
        },
        {
            "run_id": 0,
            "role": "telemetry",
            "captured_at": "2026-11-14T10:00:00+00:00",
            "database": {"queries": 2, "commits": 1},
        },
        {"run_id": 5, "database": {"queries": 1}},
    ]
    path = tmp_path / "worker.log"
    path.write_text(
        "\n".join("event=scan_telemetry " + json.dumps(row) for row in rows)
    )
    out = tmp_path / "metrics.jsonl"
    result = capture_logs(
        [path], 5, "2026-11-14T09:59:00+00:00", "2026-11-14T10:01:00+00:00", out
    )
    assert result["run_roles"]["scanner"]["database"]["queries"] == 3
    assert result["background_window_roles"]["telemetry"]["database"]["commits"] == 1
    assert result["run_roles"]["unattributed_legacy"]["database"]["queries"] == 1
    assert "must-not-copy" not in out.read_text()


def test_statistics_lock_timeout_cannot_skip_identity_conflicts(world, monkeypatch):
    # A real PostgreSQL maintenance lock must not turn fresh, contradictory provider evidence into a successful import.
    from app.connectors import create_default_registry
    from app.connectors.models import DiscoveredAsset
    from app.core.config import JobSettings, unity_staging_settings
    from app.source_systems.sync_service import prepare_scan
    from app.unity_catalog.sync.staging_model import StagedConflict, StagedDiscovery
    from app.unity_catalog.sync.staging_store import StagingStore
    from tests.source_systems.test_unity_coordination import claimed

    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    with provider(world):
        run_id, lease, factory = claimed(world)
        context, connector = prepare_scan(
            run_id,
            lease=lease,
            session_factory=factory,
            registry=create_default_registry(),
            settings=JobSettings(unity_discovery_mode="staged", stale_run_seconds=60),
        )
        store = StagingStore(context, factory, unity_staging_settings())
        store.initialize()
        checkpoint = store.next_population()
        assert checkpoint is not None
        store.commit_page(
            checkpoint,
            [
                DiscoveredAsset(
                    asset_type_code="catalog",
                    external_id="same-immutable-provider",
                    external_qualified_name=f"unity_catalog://{world[3].code}/{name}",
                    name=name,
                )
                for name in ["first", "second"]
            ],
            [],
            None,
        )
        with factory() as locker, locker.begin():
            locker.execute(
                text(
                    "LOCK TABLE source_staged_observation IN SHARE UPDATE EXCLUSIVE MODE"
                )
            )
            with store.transaction() as (db, _):
                db.execute(text("SET LOCAL lock_timeout='2s'"))
                db.execute(text("SET LOCAL statement_timeout='50ms'"))
                state = db.get_one(StagedDiscovery, run_id)
                state.attempts = 1000
                with measure_scan(run_id) as metrics:
                    store._validate_keys(db, state)
                assert metrics.coordination["staging_statistics_deferred"] == 1
                # Freezing now starts recoverable validation; finish its bounded units before checking conflicts.
                from app.unity_catalog.sync.identity_validation import step

                while not step(db, state)[0].complete:
                    db.flush()
                assert (
                    db.scalar(
                        select(func.count())
                        .select_from(StagedConflict)
                        .where(StagedConflict.run_id == run_id)
                    )
                    == 2
                )
                assert db.scalar(text("SELECT 1")) == 1
        connector.close()


def test_suite_preserves_wait_and_http_distributions_without_summing_them(tmp_path):
    # Rate experiments retain separate overlapping costs and never turn missing historical measurements into zero.
    from app.source_systems.benchmark_reporting import suite_report

    for run_id, quota in [(1, 12), (2, 8)]:
        (tmp_path / f"run-{run_id}.json").write_text(
            json.dumps(
                {
                    "run_id": run_id,
                    "status": "succeeded",
                    "validity": {"status": "passed"},
                    "performance": {
                        "settings": {"request_rate": 10},
                        "elapsed_seconds": 20,
                        "quota_seconds": quota,
                        "http_seconds": 4,
                        "requests": 100,
                    },
                }
            )
        )
    suite_report(tmp_path, 100, 150)
    result = json.loads((tmp_path / "suite.json").read_text())
    metrics = result["metric_distributions_by_rate"]["10"]
    assert result["suite_elapsed_seconds"] == 50
    assert metrics["quota_seconds"]["median"] == 10
    assert metrics["http_seconds"]["median"] == 4
    assert metrics["commits"] is None


def test_existing_campaign_history_excludes_future_and_unvalidated_reports(
    world, tmp_path
):
    # Automatic analysis reuses valid prior artifacts across campaigns, including an explicit original baseline.
    db, _, _, source, _ = world
    with provider(world):
        run = enqueue_source_sync(source, db)
        db.commit()
        directory = tmp_path / "current" / "performance"
        validity = tmp_path / "validity.json"
        validity.write_text(json.dumps({"passed": True}))
        output = analyze_run(
            db,
            run.id,
            directory,
            dataset="fixed",
            scenario="unchanged",
            validity=validity,
        )
        sample = json.loads(output.read_text())
        baseline = directory.parent / "baselines" / "original.json"
        baseline.parent.mkdir()
        previous = tmp_path / "previous" / "performance" / "run-1002.json"
        previous.parent.mkdir(parents=True)
        for path, identity, created, verified in [
            (baseline, 1001, "2019-01-01T00:00:00", True),
            (previous, 1002, "2020-01-01T00:00:00", True),
            (directory / "run-1003.json", 1003, "2021-01-01T00:00:00", False),
            (directory / "run-1004.json", 1004, "2099-01-01T00:00:00", True),
        ]:
            candidate = {
                **sample,
                "run_id": identity,
                "status": "succeeded",
                "created_at": created,
                "validity": {"status": "passed"} if verified else None,
            }
            path.write_text(json.dumps(candidate))
        result = json.loads(
            analyze_run(
                db,
                run.id,
                directory,
                dataset="fixed",
                scenario="unchanged",
                validity=validity,
            ).read_text()
        )
        assert result["comparisons"]["original_comparable_baseline"]["report"] == str(
            baseline
        )
        assert result["comparisons"]["latest_comparable"]["report"] == str(previous)
        assert [r["report"] for r in result["excluded_history"]] == [
            str(directory / "run-1003.json")
        ]
        assert "[Evidence](" in output.with_suffix(".md").read_text()


@pytest.mark.parametrize(
    "host,allowed",
    [
        ("127.0.0.1", True),
        ("::1", True),
        ("localhost", True),
        ("production.example", False),
        ("127.0.0.1.example", False),
    ],
)
def test_rate_campaign_rejects_remote_provider(host, allowed):
    # An operator typo must not turn a local benchmark workflow into provider load against a remote registration.
    from scripts.benchmark_unity import local_provider

    assert local_provider(host) is allowed


def test_campaign_preflight_reads_saved_connection(world):
    # Real PostgreSQL verifies that the load guard uses the connection host and rejects remote or missing registrations.
    from app.source_systems.model import SourceSystemConnection
    from scripts.benchmark_unity import require_local_provider

    db, _, _, source, _ = world
    with provider(world):
        require_local_provider(db.connection(), source.id)
        connection = db.scalar(
            select(SourceSystemConnection).where(
                SourceSystemConnection.source_system_id == source.id
            )
        )
        assert connection is not None
        connection.host = "production.example"
        db.flush()
        with pytest.raises(ValueError, match="loopback"):
            require_local_provider(db.connection(), source.id)
        with pytest.raises(ValueError, match="loopback"):
            require_local_provider(db.connection(), -1)
