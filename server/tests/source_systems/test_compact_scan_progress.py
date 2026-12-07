"""Compact display JSON must never replace accepted, replay-safe coverage evidence."""

import json
from datetime import timedelta

import pytest
from sqlalchemy import func, select, text

from app.assets.model import Asset
from app.connectors.errors import ConnectorDiscoveryError
from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.progress_model import ScanScopeDisplay
from app.unity_catalog.sync.enumeration_evidence import for_locators
from app.unity_catalog.sync.scope_progress import read_scopes
from app.unity_catalog.sync.staging_model import (
    StagedDiscovery,
    StagedFinalizationReceipt,
)
from app.unity_catalog.sync.staging_store import cleanup_staging
from tests.source_systems.test_unity_enumeration_replay import (
    exact,
    provider,
    receipt_set,
    scan,
    sparse,
    withheld_set,
)
from tests.source_systems.test_unity_enumeration_replay import (
    pytestmark as pytestmark,
)
from tests.source_systems.test_unity_enumeration_replay import (
    staged as staged,
)
from tests.source_systems.test_unity_enumeration_replay import (
    world as world,
)


@pytest.fixture(autouse=True)
def compact(monkeypatch):
    # All fixture runs are isolated; operator/production defaults remain unchanged.
    monkeypatch.setenv("UNITY_STAGING_COMPACT_PROGRESS", "true")


def test_compact_and_legacy_exact_evidence_and_scope_api(world, monkeypatch):
    # A repeated scan changes only documented observation/evaluation clocks across formats.
    db, _, admin, source, _ = world
    with provider(world) as remote:
        sparse(world, remote, excluded=120)
        monkeypatch.setenv("UNITY_STAGING_COMPACT_PROGRESS", "false")
        old = scan(world)
        baseline = exact(world)
        expected = read_scopes(source.id, old.id, db, admin)
        monkeypatch.setenv("UNITY_STAGING_COMPACT_PROGRESS", "true")
        new = scan(world)
    assert old.status == new.status == "succeeded"
    assert baseline == exact(world)
    assert withheld_set(world, old.id) == withheld_set(world, new.id)
    receipt_set(world, new.id)
    db.expire_all()
    new = db.get_one(SourceSystemSyncRun, new.id)
    assert all(
        asset.last_seen_at == new.started_at
        for asset in db.scalars(
            select(Asset).where(Asset.source_system_id == source.id)
        )
    )
    assert "enumerations" not in new.scope_json
    assert "scope_progress" not in new.progress_json
    assert len(json.dumps(new.progress_json)) < 16000
    page = read_scopes(source.id, new.id, db, admin, limit=100)
    assert page.total == expected.total
    assert sum(s.discovered for s in page.items) <= new.assets_discovered
    for needle in ("SALES", "outside_00", "absent", "%", "_"):
        for status in (None, "completed", "processing"):
            old_page = read_scopes(
                source.id, old.id, db, admin, search=needle, status=status, limit=100
            )
            new_page = read_scopes(
                source.id, new.id, db, admin, search=needle, status=status, limit=100
            )
            assert new_page.total == old_page.total
            assert [s.scope_id for s in new_page.items] == [
                s.scope_id for s in old_page.items
            ]
    state = db.get_one(StagedDiscovery, new.id)
    locators = list(
        db.scalars(
            select(ScanScopeDisplay.scope_id).where(ScanScopeDisplay.run_id == new.id)
        )
    )
    locators.extend(
        db.scalars(
            select(Asset.external_qualified_name).where(
                Asset.source_system_id == source.id
            )
        )
    )
    old = db.get_one(SourceSystemSyncRun, old.id)
    old_all = for_locators(db, old, locators)
    new_all = for_locators(db, new, locators)
    assert {e.model_dump_json() for e in old_all} == {
        e.model_dump_json() for e in new_all
    }
    before = [e.model_dump_json() for e in for_locators(db, new, locators[:3])]
    from app.data_products.publication_schemas import OutputElement
    from app.data_products.publication_service import complete_schema_outputs

    table = db.scalars(
        select(Asset).where(Asset.source_system_id == source.id, Asset.name == "first")
    ).first()
    assert table is not None and table.external_qualified_name is not None
    outputs = {
        "table": (
            OutputElement(
                logical_name="table",
                kind="table",
                qualified_name=table.external_qualified_name,
            ),
            table,
        )
    }
    published_before = complete_schema_outputs(db, outputs)
    before_children = {
        name: asset.id for name, (_, asset) in published_before[0].items()
    }

    # Existing bounded retention removes bulky staging but leaves authoritative individual proofs and display history.
    cutoff = state.updated_at + timedelta(days=1)
    db.rollback()
    while cleanup_staging(lambda: world[1](), cutoff, run_id=new.id):
        pass
    db.expire_all()
    new = db.get_one(SourceSystemSyncRun, new.id)
    assert db.get(StagedDiscovery, new.id) is None
    assert before == [e.model_dump_json() for e in for_locators(db, new, locators[:3])]
    assert read_scopes(source.id, new.id, db, admin).total == page.total
    published_after = complete_schema_outputs(db, outputs)
    assert {
        name: asset.id for name, (_, asset) in published_after[0].items()
    } == before_children
    assert published_after[1:] == published_before[1:]


def test_receipt_input_mismatch_fails_closed(world):
    # A missing/malformed proof cannot activate legacy global-completeness fallback.
    db = world[0]
    with provider(world):
        run = scan(world)
    assert run.status == "succeeded"
    row = db.scalars(
        select(StagedFinalizationReceipt).where(
            StagedFinalizationReceipt.run_id == run.id,
            StagedFinalizationReceipt.stage == "application_enumeration",
        )
    ).first()
    assert row is not None
    locator = row.payload["enumeration"]["container_identity"]
    row.payload = {**row.payload, "input_hash": "wrong"}
    db.flush()
    with pytest.raises(ConnectorDiscoveryError):
        for_locators(
            db, db.get_one(SourceSystemSyncRun, run.id), [locator] if locator else []
        )
    db.rollback()


def test_scope_projection_is_not_completeness_authority(world):
    # Destroying display evidence changes display availability, never accepted coverage receipts.
    db = world[0]
    with provider(world):
        run = scan(world)
    original = db.scalar(
        select(func.count())
        .select_from(StagedFinalizationReceipt)
        .where(StagedFinalizationReceipt.run_id == run.id)
    )
    db.execute(
        text("DELETE FROM source_scan_scope_display WHERE run_id=:run"), {"run": run.id}
    )
    assert (
        db.scalar(
            select(func.count())
            .select_from(StagedFinalizationReceipt)
            .where(StagedFinalizationReceipt.run_id == run.id)
        )
        == original
    )
    db.rollback()


def test_repeatable_compact_progress_benchmark(world, monkeypatch):
    # One same-build, rotated comparison measures serialization amplification without public full-fixture scans.
    import logging
    import os
    import shutil
    from pathlib import Path
    from time import perf_counter

    from app.source_systems import sync_service
    from app.unity_catalog.sync import scope_progress
    from tests.source_systems import test_unity_scan_benchmark_mysql as benchmark_module
    from tests.source_systems.test_unity_scan_benchmark_mysql import measured_scan

    output = os.environ.get("UNITY_COMPACT_BENCHMARK_OUTPUT")
    if not output:
        pytest.skip("Opt in with an output path under project test-results")
    target = Path(output).resolve()
    assert target.is_relative_to(Path(__file__).resolve().parents[3] / "test-results")
    target.parent.mkdir(parents=True, exist_ok=True)

    def drive(world):
        # Larger fixtures deliberately yield validation quanta; resume the same public run instead of enqueueing duplicates.
        result = scan(world)
        for _ in range(32):
            if result.status != "queued":
                return result
            result = sync_service.run_source_system_sync(
                result.id, session_factory=world[1]
            )
        raise AssertionError("Isolated validation quanta did not converge")

    monkeypatch.setattr(benchmark_module, "scan", drive)
    original_enumerations = sync_service._enumerations
    original_finish = scope_progress.ScopeTracker.finish
    work = {"enumeration_entries_parsed": 0, "scope_entries_serialized": 0}

    def enumerations(run):
        # Count the actual legacy parser's entries; do not perform a second serialization for instrumentation.
        values = original_enumerations(run)
        work["enumeration_entries_parsed"] += len(values)
        return values

    def finish(tracker, batch):
        # Each legacy finish serializes its full accumulated scope dictionary once.
        original_finish(tracker, batch)
        work["scope_entries_serialized"] += len(tracker.stored)

    monkeypatch.setattr(sync_service, "_enumerations", enumerations)
    monkeypatch.setattr(scope_progress.ScopeTracker, "finish", finish)
    trials = []
    campaign = perf_counter()
    db = world[0]
    with provider(world) as remote:
        sparse(world, remote, excluded=2000)
        initial = drive(world)
        if initial.status != "succeeded":
            state = db.get_one(StagedDiscovery, initial.id)
            target.with_suffix(".diagnostic.json").write_text(
                json.dumps(
                    {
                        "run": initial.model_dump(mode="json"),
                        "progress": db.get_one(
                            SourceSystemSyncRun, initial.id
                        ).progress_json,
                        "state": {
                            column.key: getattr(state, column.key)
                            for column in state.__table__.columns
                        },
                    },
                    default=str,
                    indent=2,
                )
            )
        assert initial.status == "succeeded", (
            initial.error_code,
            db.get_one(SourceSystemSyncRun, initial.id).progress_json,
            db.get_one(StagedDiscovery, initial.id).dispatch,
        )
        expected = exact(world)
        for repetition, order in enumerate(
            [(False, True), (True, False), (False, True)], 1
        ):
            for enabled in order:
                assert shutil.disk_usage(target.parent).free > 20 * 1024**3
                assert perf_counter() - campaign < 900
                monkeypatch.setenv(
                    "UNITY_STAGING_COMPACT_PROGRESS", str(enabled).lower()
                )
                work.update(enumeration_entries_parsed=0, scope_entries_serialized=0)

                class Summaries(logging.Handler):
                    def __init__(self):
                        # One bounded holder belongs to this trial, not the enclosing loop.
                        super().__init__()
                        self.values = []

                    def emit(self, record):
                        # Merge bounded all-attempt summaries without adding Asset counters or identifiers.
                        value = getattr(record, "scan_telemetry", None)
                        if isinstance(value, dict):
                            assert len(self.values) < 32
                            self.values.append(value)

                logger = logging.getLogger("app.source_systems.telemetry")
                handler = Summaries()
                logger.addHandler(handler)
                try:
                    measurement = measured_scan(world, remote)
                finally:
                    logger.removeHandler(handler)
                from app.source_systems.telemetry_store import combine

                combined = {}
                for summary in handler.values:
                    combine(
                        combined,
                        {
                            key: summary[key]
                            for key in (
                                "worker_seconds",
                                "resources",
                                "database",
                                "coordination",
                                "phases",
                                "remote",
                                "application_batches",
                            )
                        },
                    )
                measurement["telemetry"] = {**measurement["telemetry"], **combined}
                measurement["worker_summary_count"] = len(handler.values)
                assert exact(world) == expected
                db.expire_all()
                run = db.scalars(
                    select(SourceSystemSyncRun)
                    .where(SourceSystemSyncRun.source_system_id == world[3].id)
                    .order_by(SourceSystemSyncRun.id.desc())
                    .limit(1)
                ).one()
                receipts = receipt_set(world, run.id)
                sizes = db.execute(
                    text(
                        "SELECT octet_length(scope_json::text), octet_length(progress_json::text) FROM source_system_sync_run WHERE id=:run"
                    ),
                    {"run": run.id},
                ).one()
                trials.append(
                    dict(
                        repetition=repetition,
                        compact=enabled,
                        run_id=run.id,
                        execution_seconds=(
                            run.completed_at - run.started_at
                        ).total_seconds(),
                        measurement=measurement,
                        serialization_work=dict(work),
                        scope_json_bytes=sizes[0],
                        progress_json_bytes=sizes[1],
                        individual_receipts=receipts,
                        exact=True,
                    )
                )
                target.write_text(
                    json.dumps(
                        {"trials": trials, "suite_seconds": perf_counter() - campaign},
                        indent=2,
                        default=str,
                    )
                )
                # The ordinary automatic analyzer consumes the same bounded telemetry and exact-validity receipt.
                from app.source_systems.benchmark_reporting import analyze_run

                evidence = target.parent / f"trial-{repetition}-{enabled}"
                evidence.mkdir(exist_ok=True)
                validity = evidence / "validity.json"
                validity.write_text(
                    json.dumps({"passed": True, "exact": True, "receipts": receipts})
                )
                (evidence / "worker-telemetry.json").write_text(
                    json.dumps(
                        {"run_roles": {"scanner": measurement["telemetry"]}},
                        default=str,
                    )
                )
                analyze_run(
                    db,
                    run.id,
                    target.parent / "automatic-reports",
                    dataset="isolated-2000-excluded-two-selected-catalogs",
                    scenario="unchanged",
                    validity=validity,
                    raw_evidence=str(evidence),
                )
        proof_locator = db.scalar(
            select(ScanScopeDisplay.scope_id)
            .where(ScanScopeDisplay.run_id == run.id)
            .order_by(ScanScopeDisplay.scope_id)
            .limit(1)
        )
        plans = {}
        for label, sql, params in [
            (
                "enumeration_target_ancestors",
                "SELECT payload FROM source_staged_finalization_receipt WHERE run_id + 0=:run AND epoch=1 AND stage='application_enumeration' AND done AND ((md5(payload #>> '{enumeration,container_identity}') IS NULL AND payload #>> '{enumeration,container_identity}' IS NULL) OR (md5(payload #>> '{enumeration,container_identity}')=md5(:locator) AND (payload #>> '{enumeration,container_identity}') COLLATE \"C\"=:locator)) ORDER BY id LIMIT 33",
                {"run": run.id, "locator": proof_locator},
            ),
            (
                "scope_display_page",
                "SELECT payload FROM source_scan_scope_display WHERE run_id=:run AND epoch=1 ORDER BY started_at,scope_id LIMIT 50",
                {"run": run.id},
            ),
        ]:
            plans[label] = db.scalar(
                text("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + sql), params
            )
        target.with_suffix(".plans.json").write_text(
            json.dumps(plans, indent=2, default=str)
        )
        assert len({trial["measurement"]["request_count"] for trial in trials}) == 1
        assert all(
            trial["serialization_work"]
            == {"enumeration_entries_parsed": 0, "scope_entries_serialized": 0}
            for trial in trials
            if trial["compact"]
        )


@pytest.mark.parametrize("run_status", ["running", "failed", "cancelled", "succeeded"])
def test_projection_preserves_unicode_and_terminal_filters(world, run_status):
    # Python casefold and literal substring rules remain identical when display filters move to PostgreSQL.
    from datetime import UTC, datetime
    from urllib.parse import quote

    from app.connectors.models import DiscoveryBatch, DiscoveryEnumeration
    from app.unity_catalog.sync.scope_progress import CompactScopeTracker, ScopeTracker

    db, _, admin, source, _ = world
    runs = [
        SourceSystemSyncRun(
            source_system_id=source.id, trigger_type="manual", status=run_status
        )
        for _ in range(2)
    ]
    db.add_all(runs)
    db.flush()
    db.add(
        StagedDiscovery(
            run_id=runs[1].id, source_id=source.id, input_hash="test", scope={}
        )
    )
    db.flush()
    batch = DiscoveryBatch(
        is_complete=False,
        enumerations=tuple(
            DiscoveryEnumeration(
                container_identity=f"unity://{source.code}/{quote(name, safe='')}",
                asset_type_codes=("schema",),
                status="complete" if index % 2 else "incomplete",
            )
            for index, name in enumerate(
                ["Straße", "STRASSE", "日本語", "literal_%", "Case", "case"]
            )
        ),
    )
    old, new = ScopeTracker(runs[0]), CompactScopeTracker(db, runs[1], batch)
    old.now = new.now = datetime.now(UTC)
    old.finish(batch)
    new.finish(batch)
    db.flush()
    for search in ["strasse", "STRAẞE", "%", "_", "日本", "CASE", "absent"]:
        for status in [
            None,
            "completed",
            "warning",
            "failed",
            "cancelled",
            "processing",
        ]:
            for changes in [False, True]:
                left = read_scopes(
                    source.id,
                    runs[0].id,
                    db,
                    admin,
                    search=search,
                    status=status,
                    changes_only=changes,
                    offset=1,
                    limit=2,
                )
                right = read_scopes(
                    source.id,
                    runs[1].id,
                    db,
                    admin,
                    search=search,
                    status=status,
                    changes_only=changes,
                    offset=1,
                    limit=2,
                )
                assert right.total == left.total
                assert [(x.scope_id, x.status) for x in right.items] == [
                    (x.scope_id, x.status) for x in left.items
                ]
    db.rollback()
