"""Bounded Unity application settings, payloads and committed evidence on real PostgreSQL."""

import gc
import logging
from uuid import NAMESPACE_URL, uuid5

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select, text

from app.assets.model import Asset
from app.audit.model import AuditRecord
from app.core.config import UnityStagingSettings
from app.core.database.timestamps import preserve_updated_at
from app.source_systems.telemetry_store import combine
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    scan,
)
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_concurrency import provider


@pytest.fixture(autouse=True)
def staged(monkeypatch):
    # Only fixture-owned schemas are used; the public benchmark remains untouched.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_MODE", "verify")
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_MODE", "bulk")
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_BATCH_BYTES", "8388608")


def batch_metrics(caplog, run_id):
    # Aggregate the same completed execution records as the automatic benchmark report.
    totals = {}
    for record in caplog.records:
        row = getattr(record, "scan_telemetry", {})
        if row.get("run_id") == run_id:
            combine(totals, row.get("application_batches", {}))
    return totals


@pytest.mark.parametrize("size", [100, 500, 1000])
def test_actual_batches_and_mixed_steward_missing_changes(
    world, monkeypatch, caplog, size
):
    # A wide column population spans real receipts; reappearance and concurrent stewardship are preserved in a mixed batch.
    from app.unity_catalog.sync import comparison as unity_comparison
    from tests.source_systems.test_unity_scan_benchmark_mysql import inventory

    caplog.set_level(logging.INFO, logger="app.source_systems.telemetry")
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_BATCH_SIZE", "100")
    db = world[0]
    with provider(world) as remote:
        remote["rows"][0]["columns"] = [
            {
                "name": f"c{i:04}",
                "column_id": str(uuid5(NAMESPACE_URL, f"fixture-column-{i}")),
                "type_name": "STRING",
                "position": i,
                "comment": "Provider description",
            }
            for i in range(1100)
        ]
        assert scan(world).status == "succeeded"
        identifiers = {a.external_id: a.id for a in assets(world)}
        removed = remote["rows"][0]["columns"].pop(0)
        assert scan(world).status == "succeeded"
        missing = next(a for a in assets(world) if a.name == "c0000")
        assert missing.status == "missing"
        remote["rows"][0]["columns"].insert(0, removed)
        remote["rows"][0]["columns"][1]["type_name"] = "BIGINT"
        steward_id = next(a.id for a in assets(world) if a.name == "c0002")
        calculate = unity_comparison.calculate

        def edit(store):
            # The editor commits after classification, before current target locks are acquired.
            calculate(store)
            with store.factory() as editor, editor.begin():
                editor.get_one(
                    Asset, steward_id
                ).description = "Steward during classification"

        monkeypatch.setattr(unity_comparison, "calculate", edit)
        monkeypatch.setenv("UNITY_STAGING_APPLICATION_BATCH_SIZE", str(size))
        # Isolate transaction-cost regression from cyclic garbage left by prerequisites and unrelated tests.
        gc.collect()
        collection_enabled = gc.isenabled()
        gc.disable()
        try:
            result = scan(world)
        finally:
            # Normal repeat/recovery scans retain collection, even when the timed sample fails.
            if collection_enabled:
                gc.enable()
        assert result.status == "succeeded", result.error_code
        db.expire_all()
        assert identifiers == {a.external_id: a.id for a in assets(world)}
        assert next(a for a in assets(world) if a.name == "c0000").status == "active"
        assert (
            db.get_one(Asset, steward_id).description == "Steward during classification"
        )
        metrics = batch_metrics(caplog, result.id)["metadata"]
        assert metrics["max_rows"] == size
        assert metrics["max_seconds"] <= 2.5
        assert (
            sum(
                count
                for bound, count in metrics["duration_buckets"].items()
                if bound != "over" and float(bound) <= 1.5
            )
            >= 0.95 * metrics["transactions"]
        )
        assert metrics["max_payload_bytes"] <= 8388608
        assert sum(metrics["duration_buckets"].values()) == metrics["transactions"]
        assert sum(metrics["row_buckets"].values()) == metrics["transactions"]
        baseline = inventory(world)
        audit = db.scalar(select(func.count()).select_from(AuditRecord))
        # The next unchanged run must preserve semantic rows and audit even after mixed operational and semantic work.
        monkeypatch.setattr(unity_comparison, "calculate", calculate)
        repeated = scan(world)
        assert (
            repeated.status == "succeeded"
            and repeated.assets_created == repeated.assets_updated == 0
        )
        assert baseline == inventory(world)
        assert db.scalar(select(func.count()).select_from(AuditRecord)) == audit


def test_payload_prefix_splits_without_advancing_past_unapplied_rows(
    world, monkeypatch, caplog
):
    # The normalized envelope includes containment and evidence fields, so a byte cap safely reduces the actual row count.
    caplog.set_level(logging.INFO, logger="app.source_systems.telemetry")
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_BATCH_SIZE", "1000")
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_BATCH_BYTES", "4096")
    with provider(world) as remote:
        remote["rows"][0]["columns"] = [
            {
                "name": f"c{i}",
                "type_name": "STRING",
                "position": i,
                "comment": "é" * 120,
            }
            for i in range(30)
        ]
        result = scan(world)
        assert result.status == "succeeded", result.error_code
        metrics = batch_metrics(caplog, result.id)["metadata"]
        assert metrics["max_payload_bytes"] <= 4096
        assert metrics["max_rows"] < 1000
        assert metrics["rows"] == result.assets_discovered == len(assets(world))
        assert metrics["transactions"] > 1


def test_oversized_single_asset_fails_without_column_completeness(world, monkeypatch):
    # A single record cannot silently bypass the application payload cap or certify its unapplied columns complete.
    from app.source_systems.scan_model import DiscoveredContainer

    monkeypatch.setenv("UNITY_STAGING_APPLICATION_BATCH_SIZE", "1000")
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_BATCH_BYTES", "1024")
    with provider(world) as remote:
        remote["rows"][0]["comment"] = "x" * 10000
        result = scan(world)
        assert result.status == "failed"
        assert result.assets_marked_missing == 0
        rows = (
            world[0]
            .scalars(
                select(DiscoveredContainer).where(
                    DiscoveredContainer.source_system_id == world[3].id,
                    DiscoveredContainer.kind == "table",
                )
            )
            .all()
        )
        assert all(not r.enumeration_complete for r in rows)


@pytest.mark.parametrize("failure", ["none", "python", "rollback", "database"])
def test_timestamp_scope_restores_before_later_semantic_edit(world, failure):
    # Nested bookkeeping scopes cannot leave timestamp suppression enabled for a later ordinary edit on the same connection.
    with provider(world):
        assert scan(world).status == "succeeded"
        db = world[0]
        asset = next(a for a in assets(world) if a.name == "first")
        identifier, previous = asset.id, asset.updated_at
        try:
            with preserve_updated_at(db):
                with preserve_updated_at(db):
                    db.connection().execute(
                        text(
                            "UPDATE asset SET last_seen_at=timezone('UTC',clock_timestamp()) WHERE id=:id"
                        ),
                        {"id": identifier},
                    )
                if failure == "python":
                    raise ValueError("synthetic bookkeeping interruption")
                if failure == "rollback":
                    db.rollback()
                    raise ValueError("service already rolled back")
                if failure == "database":
                    db.connection().execute(text("SELECT 1/0"))
        except ValueError:
            pass
        except Exception as error:
            from sqlalchemy.exc import DBAPIError

            assert failure == "database" and isinstance(error, DBAPIError)
            assert getattr(error.orig, "sqlstate", None) == "22012"
            db.rollback()
        assert (
            db.scalar(
                text("SELECT current_setting('marketplace.preserve_updated_at',true)")
            )
            != "on"
        )
        asset.description = "Later semantic edit must advance its timestamp"
        db.commit()
        db.refresh(asset)
        assert asset.updated_at > previous


@pytest.mark.parametrize(
    "values",
    [
        {"application_batch_size": 0},
        {"application_batch_size": 1001},
        {"application_batch_bytes": 0},
        {"application_batch_bytes": 67108865},
    ],
)
def test_invalid_application_budgets_rejected(values):
    # Operator mistakes must not permit unbounded transactions.
    with pytest.raises(ValidationError):
        UnityStagingSettings(**values)


def test_application_budgets_are_pinned_until_the_next_run(world, monkeypatch):
    # Recovery retains the accepted row and payload bounds even when operator defaults change.
    from app.connectors import create_default_registry
    from app.core.config import JobSettings
    from app.source_systems.sync_service import prepare_scan
    from tests.source_systems.test_unity_coordination import claimed

    monkeypatch.setenv("UNITY_STAGING_APPLICATION_BATCH_SIZE", "500")
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_BATCH_BYTES", "16384")
    with provider(world):
        run_id, lease, factory = claimed(world)
        monkeypatch.setenv("UNITY_STAGING_APPLICATION_BATCH_SIZE", "1000")
        monkeypatch.setenv("UNITY_STAGING_APPLICATION_BATCH_BYTES", "32768")
        context, connector = prepare_scan(
            run_id,
            lease=lease,
            session_factory=factory,
            registry=create_default_registry(),
            settings=JobSettings(unity_discovery_mode="staged", stale_run_seconds=60),
        )
        try:
            assert context.batch_size == 500
            assert context.application_batch_bytes == 16384
        finally:
            connector.close()


@pytest.mark.parametrize("size", [500, 1000])
def test_large_batch_partial_columns_stay_incomplete_until_recovery(
    world, monkeypatch, size
):
    # Even the largest candidate needs several receipts for wide tables and cannot certify an interrupted population.
    from app.source_systems import sync_service
    from app.source_systems.scan_model import DiscoveredContainer
    from tests.source_systems.test_unity_durable_staging import CrashedWorker, recover

    monkeypatch.setenv("UNITY_STAGING_APPLICATION_BATCH_SIZE", str(size))
    original = sync_service._batch
    committed = False

    def interrupt(context, batch, *args, **kwargs):
        # Stop after a committed prefix; the uncommitted remainder must remain pending.
        nonlocal committed
        if committed:
            raise CrashedWorker()
        result = original(context, batch, *args, **kwargs)
        if any(a.asset_type_code == "column" for a in batch.assets):
            committed = True
        return result

    with provider(world) as remote:
        remote["rows"][0]["columns"] = [
            dict(name=f"wide{i}", type_name="STRING", position=i) for i in range(1200)
        ]
        monkeypatch.setattr(sync_service, "_batch", interrupt)
        with pytest.raises(CrashedWorker):
            scan(world)
        db = world[0]
        db.expire_all()
        table = db.scalar(
            select(DiscoveredContainer).where(
                DiscoveredContainer.source_system_id == world[3].id,
                DiscoveredContainer.name == "first",
                DiscoveredContainer.kind == "table",
            )
        )
        assert table is not None and not table.enumeration_complete
        monkeypatch.setattr(sync_service, "_batch", original)
        result = recover(world)
        assert result.status == "succeeded", result.error_code
        db.expire_all()
        assert db.get_one(DiscoveredContainer, table.id).enumeration_complete


def test_benchmark_clock_contract_reports_regressions(tmp_path):
    # Exact unchanged checks keep semantic clocks, while this separate contract allows only legitimate operational advancement.
    import gzip
    import json

    from scripts.benchmark_unity import validate_operational_clocks

    before, after = tmp_path / "before.gz", tmp_path / "after.gz"

    def write(path, rows):
        # Use the same streamed evidence representation as the retained-fixture benchmark.
        with gzip.open(path, "wt") as stream:
            for row in rows:
                stream.write(json.dumps(row) + "\n")

    write(before, [[1, "2026-01-01", "2026-01-01", False], [2, None, None, False]])
    write(after, [[1, "2026-01-02", "2026-01-02", True], [2, None, None, False]])
    assert validate_operational_clocks(before, after, "2026-01-02")["passed"]
    write(after, [[1, "2026-01-02", "2026-01-01", True], [2, None, None, False]])
    assert not validate_operational_clocks(before, after, "2026-01-02")["passed"]
    write(
        after, [[1, "2026-01-02", "2026-01-02", True], [2, "2026-01-02", None, False]]
    )
    assert not validate_operational_clocks(before, after, "2026-01-02")["passed"]


def test_batch_report_aggregates_maxima_and_handles_old_evidence():
    # Completed logs take precedence over periodic snapshots and historical missing metrics remain unavailable.
    from app.source_systems.benchmark_reporting import application_batches

    assert application_batches({})["availability"] == "unavailable"
    result = application_batches(
        {
            "log_operations": {
                "run_roles": {
                    "scanner": {
                        "application_batches": {
                            "metadata": {
                                "transactions": 2,
                                "max_rows": 500,
                                "rows": 900,
                            }
                        }
                    }
                }
            }
        }
    )
    assert result["kinds"]["metadata"]["max_rows"] == 500


@pytest.mark.parametrize("size", [500, 1000])
def test_cancellation_during_large_application_revokes_next_batch(
    world, monkeypatch, size
):
    # Cancellation between committed column prefixes leaves no opportunity for a later application commit or false completeness.
    from time import monotonic

    from app.source_systems import sync_service
    from app.source_systems.progress import cancel_scan
    from app.source_systems.scan_model import DiscoveredContainer
    from app.users.model import User

    monkeypatch.setenv("UNITY_STAGING_APPLICATION_BATCH_SIZE", str(size))
    original = sync_service._batch
    cancelled = False

    def cancel_after_prefix(context, batch, *args, **kwargs):
        # The authorized manager revokes the run as soon as one bounded application receipt commits.
        nonlocal cancelled
        result = original(context, batch, *args, **kwargs)
        if batch.assets and not cancelled:
            with world[1]() as manager:
                started = monotonic()
                cancel_scan(
                    world[3].id,
                    context.run_id,
                    manager,
                    manager.get_one(User, world[2].id),
                )
                assert monotonic() - started < 5
            cancelled = True
        return result

    with provider(world) as remote:
        remote["rows"][0]["columns"] = [
            dict(name=f"cancel{i}", type_name="STRING", position=i) for i in range(1200)
        ]
        monkeypatch.setattr(sync_service, "_batch", cancel_after_prefix)
        result = scan(world)
        assert cancelled and result.status == "cancelled"
        db = world[0]
        db.expire_all()
        assert len(assets(world)) <= size
        table = db.scalar(
            select(DiscoveredContainer).where(
                DiscoveredContainer.source_system_id == world[3].id,
                DiscoveredContainer.kind == "table",
                DiscoveredContainer.name == "first",
            )
        )
        assert table is None or not table.enumeration_complete


def test_benchmark_product_clock_contract(tmp_path):
    # Unchanged compatibility cannot justify an unrelated Product modification timestamp; valid fresh assessments may advance both.
    import gzip
    import json

    from scripts.benchmark_unity import validate_operational_clocks

    before, after = tmp_path / "before.gz", tmp_path / "after.gz"
    with gzip.open(before, "wt") as stream:
        stream.write(
            json.dumps(["product:1", "2026-01-01", "2026-01-01", "compatibility"])
            + "\n"
        )
    for updated, assessed, valid in [
        ("2026-01-02", "2026-01-02", True),
        ("2026-01-02", "2026-01-01", False),
        ("2025-01-01", "2026-01-02", False),
    ]:
        with gzip.open(after, "wt") as stream:
            stream.write(
                json.dumps(["product:1", updated, assessed, "compatibility"]) + "\n"
            )
        assert (
            validate_operational_clocks(before, after, "2026-01-02")["passed"] is valid
        )


@pytest.mark.parametrize("fault", ["lock", "statement", "none"])
def test_comparison_statistics_are_narrow_optional_and_restore_transaction(
    world, fault
):
    # Real PostgreSQL lock/statement timeouts must defer optional planner work while the outer domain transaction remains usable.
    from time import monotonic

    from sqlalchemy import event

    from app.source_systems.model import SourceSystem
    from app.source_systems.telemetry import measure_scan
    from app.unity_catalog.sync.comparison import _refresh_change_statistics

    db, factory, _, source, _ = world
    engine = factory.kw["bind"]
    statements = []

    def observe(cursor, statement, parameters, context):
        # Inject a server-side deadline only inside the optional maintenance SAVEPOINT.
        if statement.startswith("ANALYZE source_staged_change"):
            statements.append(statement)
            if fault == "statement":
                cursor.execute("SET LOCAL statement_timeout='5ms'")
                cursor.execute("SELECT pg_sleep(.05)")

    event.listen(engine, "do_execute", observe)
    try:
        with factory() as holder, holder.begin(), factory() as actor, actor.begin():
            if fault == "lock":
                holder.execute(
                    text(
                        "LOCK TABLE source_staged_change IN SHARE UPDATE EXCLUSIVE MODE"
                    )
                )
            previous = actor.scalar(text("SELECT current_setting('lock_timeout')"))
            previous_statement = actor.scalar(
                text("SELECT current_setting('statement_timeout')")
            )
            with measure_scan(0) as metric:
                started = monotonic()
                _refresh_change_statistics(actor)
                assert monotonic() - started < 1
            assert (
                actor.scalar(text("SELECT current_setting('lock_timeout')")) == previous
            )
            assert (
                actor.scalar(text("SELECT current_setting('statement_timeout')"))
                == previous_statement
            )
            actor.get_one(
                SourceSystem, source.id
            ).description = "Valid domain edit after maintenance"
            assert metric.coordination.get("comparison_statistics_deferred", 0) == int(
                fault != "none"
            )
            assert metric.coordination.get("comparison_statistics_refreshed", 0) == int(
                fault == "none"
            )
        db.expire_all()
        assert (
            db.get_one(SourceSystem, source.id).description
            == "Valid domain edit after maintenance"
        )
        assert statements and all(
            "facts" not in statement and "target_state" not in statement
            for statement in statements
        )
    finally:
        event.remove(engine, "do_execute", observe)


def test_benchmark_archive_requires_explicit_abandonment(world, monkeypatch, tmp_path):
    # A verified archive cannot silently claim that recoverable failed work released its reservation.
    from app.unity_catalog.sync.staging_model import StagedDiscovery
    from app.unity_catalog.sync.staging_store import manage_retained_staging
    from scripts import benchmark_unity

    db, factory, _, _, _ = world
    monkeypatch.setattr(benchmark_unity, "engine", factory.kw["bind"])
    monkeypatch.setattr(benchmark_unity, "SessionLocal", factory)
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_BATCH_BYTES", "1024")
    with provider(world) as remote:
        remote["rows"][0]["comment"] = "x" * 10000
        result = scan(world)
        assert result.status == "failed"
        with pytest.raises(RuntimeError, match="explicitly abandon"):
            benchmark_unity.archive_staging(result.id, tmp_path / "recoverable")
        assert (tmp_path / "recoverable/manifest.json").exists()
        db.expire_all()
        assert db.get(StagedDiscovery, result.id) is not None
        manage_retained_staging(factory, result.id, resume=False)
        benchmark_unity.archive_staging(result.id, tmp_path / "abandoned")
        db.expire_all()
        assert db.get(StagedDiscovery, result.id) is None


def test_missing_subtraction_remains_set_based_when_statistics_are_deferred(
    world, monkeypatch
):
    # An absent current-run histogram cannot turn missing detection into a retained change-table scan per Asset.
    from app.source_systems.telemetry import coordination_metric
    from app.unity_catalog.sync import comparison as unity_comparison
    from app.unity_catalog.sync.comparison_queries import MISSING
    from app.unity_catalog.sync.staging_model import StagedDiscovery
    from tests.source_systems.test_unity_scan_benchmark_mysql import inventory

    monkeypatch.setenv("UNITY_STAGING_APPLICATION_BATCH_SIZE", "1000")
    original = unity_comparison._missing
    plans = []

    def deferred(db):
        # Simulate the separately tested safe maintenance deferral, preserving deliberately stale run statistics.
        coordination_metric("comparison_statistics_deferred")

    def inspect(store):
        # Inspect before application advances observation clocks; subtraction must read accepted matches only once.
        original(store)
        with store.transaction() as (db, run):
            state = db.get_one(StagedDiscovery, run.id)
            plan = db.scalar(
                text("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + MISSING),
                dict(
                    run=run.id,
                    epoch=state.epoch,
                    source=store.context.source_id,
                    cursor=0,
                    window_end=9223372036854775807,
                    limit=store.settings.comparison_batch_size,
                    started=store.context.started_at,
                    all_catalogs=True,
                    catalogs=[],
                    all_schemas=True,
                    schemas=[],
                ),
            )
            plans.append(plan)

    def completed_scan():
        # Bounded identity work can yield; resume that same parent rather than treating queued progress as terminal failure.
        from app.source_systems.sync_service import run_source_system_sync

        result = scan(world)
        for _ in range(100):
            if result.status != "queued":
                return result
            result = run_source_system_sync(result.id, session_factory=world[1])
        raise AssertionError("fixture parent did not finish")

    with provider(world) as remote:
        remote["rows"][0]["columns"] = [
            dict(name=f"stale{i}", type_name="STRING", position=i) for i in range(2500)
        ]
        assert completed_scan().status == "succeeded"
        baseline = inventory(world)
        monkeypatch.setattr(unity_comparison, "_refresh_change_statistics", deferred)
        monkeypatch.setattr(unity_comparison, "_missing", inspect)
        result = completed_scan()
        assert (
            result.status == "succeeded"
            and result.assets_updated == result.assets_marked_missing == 0
        )
        assert inventory(world) == baseline
        assert plans and plans[0][0]["Plan"]["Actual Rows"] == 0

        def nodes(node):
            # Access-path shape, rather than a fragile time threshold, guards against the repeated-probe regression.
            yield node
            for child in node.get("Plans", []):
                yield from nodes(child)

        all_nodes = list(nodes(plans[0][0]["Plan"]))
        # No global subtraction remains: accepted-target probes are bounded by the selected source window.
        assert not any(node["Node Type"] == "SetOp" for node in all_nodes)
        assert all(
            node.get("Actual Loops", 0) <= 500
            for node in all_nodes
            if node.get("Relation Name") == "source_staged_change"
        )
        assert any(
            node.get("Index Name") == "ix_staged_change_accepted_targets"
            for node in all_nodes
        )


def test_coverage_blockers_are_materialized_once_and_match_previous_predicates(world):
    # Withheld and conflicting descendants must protect the same scopes without repeated change-table scans per container.
    from sqlalchemy import exists, or_

    from app.source_systems.scan_model import DiscoveredContainer as C
    from app.unity_catalog.sync.finalization import _blocked_coverage_statement
    from app.unity_catalog.sync.staging_model import StagedChange as H
    from app.unity_catalog.sync.staging_model import StagedConflict as F

    db = world[0]
    with provider(world) as remote:
        assert scan(world).status == "succeeded"
        # A conflicting provider ID holds descendants while other observations still apply through the proven path.
        remote["rows"].append(
            {
                **remote["rows"][0],
                "name": "conflicting",
                "full_name": "main.sales.conflicting",
            }
        )
        result = scan(world)
        assert result.status in {"succeeded", "partially_succeeded"}
        db.expire_all()
        ids = list(db.scalars(select(C.id).where(C.source_system_id == world[3].id)))
        name, f, h = C.qualified_name.collate("C"), F.locator, H.locator
        old = select(C.id).where(
            C.id.in_(ids),
            or_(
                exists(
                    select(F.id).where(
                        F.run_id == result.id,
                        F.epoch == 1,
                        or_(
                            f.is_(None),
                            f == name,
                            func.left(name, func.length(f) + 1) == f + "/",
                            func.left(f, func.length(name) + 1) == name + "/",
                        ),
                    )
                ),
                exists(
                    select(H.id).where(
                        H.run_id == result.id,
                        H.epoch == 1,
                        H.category != "potentially_missing",
                        or_(H.category == "withheld", H.applied_asset_id.is_(None)),
                        or_(h == name, (h >= name + "/") & (h < name + "0")),
                    )
                ),
            ),
        )
        new = _blocked_coverage_statement(ids, result.id, 1, True)
        assert set(db.scalars(new)) == set(db.scalars(old))
        assert set(db.scalars(new))
        compiled = new.compile(
            dialect=db.get_bind().dialect, compile_kwargs={"render_postcompile": True}
        )
        plan = (
            db.connection()
            .exec_driver_sql(
                "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + str(compiled),
                compiled.params,
            )
            .scalar_one()
        )

        def nodes(node):
            # Both conflict and unapplied evidence have one physical pass per bounded coverage statement.
            yield node
            for child in node.get("Plans", []):
                yield from nodes(child)

        scans = [
            node
            for node in nodes(plan[0]["Plan"])
            if node.get("Relation Name")
            in {"source_staged_change", "source_staged_conflict"}
        ]
        assert scans and all(node.get("Actual Loops", 0) <= 1 for node in scans)
        assert "MATERIALIZED" in str(compiled)


def test_benchmark_inventory_clocks_do_not_regress(tmp_path):
    # Inventory observation and generation bookkeeping may advance; the separate semantic snapshot retains completeness and links.
    import gzip
    import json

    from scripts.benchmark_unity import validate_operational_clocks

    before, after = tmp_path / "before.gz", tmp_path / "after.gz"
    with gzip.open(before, "wt") as stream:
        stream.write(
            json.dumps(["inventory:1", "2026-01-01", "2026-01-01", "inventory", 10])
            + "\n"
        )
    for observed, updated, generation, valid in [
        ("2026-01-02", "2026-01-02", 11, True),
        ("2025-01-01", "2026-01-02", 11, False),
        ("2026-01-02", "2026-01-02", 9, False),
    ]:
        with gzip.open(after, "wt") as stream:
            stream.write(
                json.dumps(["inventory:1", observed, updated, "inventory", generation])
                + "\n"
            )
        assert (
            validate_operational_clocks(before, after, "2026-01-02")["passed"] is valid
        )


def test_staging_retention_preserves_generation_qualified_publication_receipt(
    world, monkeypatch
):
    # Removing terminal staging must not lose publication evidence or let that older proof certify a new incomplete generation.
    from datetime import UTC, datetime, timedelta

    from app.source_systems.jobs import enqueue_source_sync
    from app.source_systems.model import SourceSystemSyncRun
    from app.unity_catalog.sync.generation_coverage import finalization_pending
    from app.unity_catalog.sync.staging_model import StagedDiscovery
    from app.unity_catalog.sync.staging_store import cleanup_staging

    db, factory, _, source, _ = world
    with provider(world):
        result = scan(world)
        assert result.status == "succeeded"
        assert not finalization_pending(db, source.id, lock=True)
        db.rollback()
        audit_before = db.scalar(select(func.count()).select_from(AuditRecord))
        db.rollback()
        before = datetime.now(UTC).replace(tzinfo=None) + timedelta(seconds=1)
        while cleanup_staging(factory, before, 1000, run_id=result.id):
            pass
        db.expire_all()
        assert db.get(StagedDiscovery, result.id) is None
        assert db.scalar(select(func.count()).select_from(AuditRecord)) == audit_before
        run = db.get_one(SourceSystemSyncRun, result.id)
        receipt = (run.scope_json or {})["unity_finalization_receipt"]
        assert isinstance(receipt, dict)
        assert (
            receipt["run_id"] == run.id
            and receipt["generation"] == run.execution_generation
        )
        assert not finalization_pending(db, source.id, lock=True)
        db.rollback()
        # A later half-applied parent blocks readiness, regardless of the valid receipt retained by the previous scan.
        from app.source_systems import sync_service
        from app.source_systems.progress import cancel_scan
        from tests.source_systems.test_unity_durable_staging import CrashedWorker

        later = enqueue_source_sync(db.get_one(type(source), source.id), db)
        db.commit()
        original = sync_service._batch

        def interrupt(*args, **kwargs):
            # Crash after one real committed application prefix, before enumeration/downstream completion.
            original(*args, **kwargs)
            raise CrashedWorker()

        monkeypatch.setattr(sync_service, "_batch", interrupt)
        with pytest.raises(CrashedWorker):
            sync_service.run_source_system_sync(later.id, session_factory=factory)
        db.expire_all()
        assert later.id > result.id and finalization_pending(db, source.id)
        assert cancel_scan(source.id, later.id, db, world[2]).status == "cancelled"
        assert finalization_pending(db, source.id)


@pytest.mark.parametrize(
    "field,value",
    [
        ("version", 2),
        ("generation", -1),
        ("epoch", 0),
        ("run_id", 999),
        ("required_complete", False),
        ("version", True),
    ],
)
def test_retained_completion_receipt_rejects_unknown_or_stale_proof(field, value):
    # Receipt format and exact generation binding cannot be bypassed by truthy or future values.
    from app.unity_catalog.sync.generation_coverage import _retained_complete

    proof = dict(
        version=1,
        run_id=1,
        generation=2,
        epoch=1,
        finalization_version=1,
        required_complete=True,
    )
    assert _retained_complete(proof, 1, 2)
    proof[field] = value
    assert not _retained_complete(proof, 1, 2)


def test_benchmark_inventory_oracle_includes_completeness_and_diagnostics(
    world, monkeypatch, tmp_path
):
    # Exact validity must detect lost inventory coverage and diagnostic state, even while Asset totals remain equal.
    from app.source_systems.scan_model import DiscoveredContainer
    from scripts import benchmark_unity

    db, factory, _, source, _ = world
    monkeypatch.setattr(benchmark_unity, "engine", factory.kw["bind"])
    with provider(world):
        assert scan(world).status == "succeeded"
        baseline = benchmark_unity.snapshot(source.id, tmp_path / "before")
        container = db.scalar(
            select(DiscoveredContainer)
            .where(DiscoveredContainer.source_system_id == source.id)
            .order_by(DiscoveredContainer.id)
        )
        assert container is not None
        container.enumeration_complete = not container.enumeration_complete
        db.commit()
        changed = benchmark_unity.snapshot(source.id, tmp_path / "coverage")
        assert (
            changed["assets"] == baseline["assets"]
            and changed["inventory"] != baseline["inventory"]
        )
        container.diagnostics = {"state": "missing", "run_id": 999}
        db.commit()
        diagnostic = benchmark_unity.snapshot(source.id, tmp_path / "diagnostics")
        assert diagnostic["inventory"] != changed["inventory"]
