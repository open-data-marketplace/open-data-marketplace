"""History overhead scales with bounded candidate windows, not retained revisions."""

import json
import tracemalloc
from collections import Counter
from pathlib import Path
from statistics import median

import pytest
from sqlalchemy import event, select, text

from app.assets import history_service
from app.assets.history_model import AssetHistory
from app.assets.model import Asset, AssetAttributeType, AssetAttributeValue, AssetType
from app.assets.source_sync_service import mark_assets_missing
from app.audit.service import set_audit_actor
from tests.source_systems.test_scan_policy_mysql import world as world


@pytest.mark.parametrize(
    "population,changed,transition",
    [
        (1, 1, "rename"),
        (50, 1, "rename"),
        (50, 50, "rename"),
        (500, 500, "rename"),
        (1001, 1001, "missing"),
    ],
)
def test_bounded_snapshot_reads_sizes_and_buffer_release(
    world, monkeypatch, population, changed, transition
):
    db, factory, actor, source, _domains = world
    kind = db.scalars(select(AssetType).where(AssetType.code == "table")).one()
    assets = [
        Asset(
            asset_type_id=kind.id,
            source_system_id=source.id,
            name=f"bounded-{number}",
            origin="discovered",
            external_id=f"bounded-{number}",
        )
        for number in range(population)
    ]
    db.add_all(assets)
    definition = AssetAttributeType(
        asset_type_id=kind.id,
        code=f"historical_structure_{source.id}",
        name="Historical structure",
        data_type="json",
    )
    db.add(definition)
    db.flush()
    payload = {
        "fields": [
            {"name": f"field_{number}", "type": "STRING", "nullable": number % 2 == 0}
            for number in range(32)
        ]
    }
    db.add_all(
        AssetAttributeValue(
            asset_id=asset.id,
            asset_type_id=kind.id,
            attribute_type_id=definition.id,
            data_type="json",
            position=0,
            value_json=payload,
        )
        for asset in assets
    )
    db.commit()
    set_audit_actor(db, actor)
    candidates = assets[:changed]
    queries = []
    sizes = []
    operations = Counter()
    affected_rows = Counter()
    unknown_rowcounts = Counter()
    normalized_peak = 0
    original = history_service.build_snapshot

    def snapshot(*args, **kwargs):
        state = original(*args, **kwargs)
        sizes.append(len(state.document_json.encode("utf-8")))
        return state

    def statement(_connection, _cursor, sql, *_args):
        operation = sql.lstrip().split(None, 1)[0].upper()
        operations[operation] += 1
        if operation == "SELECT":
            queries.append(sql)

    def written(_connection, cursor, sql, *_args):
        operation = sql.lstrip().split(None, 1)[0].upper()
        if operation in {"INSERT", "UPDATE", "DELETE"}:
            if cursor.rowcount >= 0:
                affected_rows[operation] += cursor.rowcount
            else:
                unknown_rowcounts[operation] += 1

    monkeypatch.setattr(history_service, "build_snapshot", snapshot)
    tracemalloc.start()
    event.listen(factory.kw["bind"], "before_cursor_execute", statement)
    event.listen(factory.kw["bind"], "after_cursor_execute", written)
    try:
        for offset in range(0, changed, history_service.WINDOW_SIZE):
            window = candidates[offset : offset + history_service.WINDOW_SIZE]
            if transition == "missing":
                assert mark_assets_missing(db, window) == len(window)
            else:
                history_service.stage_existing_many(db, window)
                for asset in window:
                    asset.name += "-changed"
                db.flush()
            coordinator = db.info["asset_history_coordinator"]
            normalized_peak = max(
                normalized_peak,
                sum(
                    len(entry.before.document_json.encode("utf-8"))
                    for frame in coordinator.frames.values()
                    for entry in frame.entries.values()
                ),
            )
            history_service.finalize_history_unit(
                db,
                asset_ids=[asset.id for asset in window],
                seal_source_id=source.id,
            )
            assert all(not frame.entries for frame in coordinator.frames.values())
        _current, peak = tracemalloc.get_traced_memory()
        db.commit()
    finally:
        event.remove(factory.kw["bind"], "before_cursor_execute", statement)
        event.remove(factory.kw["bind"], "after_cursor_execute", written)
        tracemalloc.stop()
    assert "asset_history_coordinator" not in db.info
    assert len(sizes) == changed * 2
    windows = (changed + history_service.WINDOW_SIZE - 1) // history_service.WINDOW_SIZE
    revision_queries = [sql for sql in queries if "unnest(" in sql]
    assert len(revision_queries) == windows
    # One before-value join, after-core projection, after-value join and latest-revision read.
    history_queries = [
        sql
        for sql in queries
        if "asset_attribute_value" in sql or "unnest(" in sql or "FROM asset " in sql
    ]
    assert len(history_queries) <= windows * 5
    assert normalized_peak <= history_service.WINDOW_SIZE * max(sizes)
    rows = list(
        db.scalars(
            select(AssetHistory).where(
                AssetHistory.asset_id.in_([a.id for a in assets])
            )
        )
    )
    assert len(rows) == changed
    assert all(
        row.previous_state_json["attributes"][definition.code] == payload
        for row in rows
    )
    output = (
        Path(__file__).resolve().parents[3] / "test-results" / "asset-history-phase2"
    )
    output.mkdir(parents=True, exist_ok=True)
    ordered = sorted(sizes)
    suffix = "-missing" if transition == "missing" else ""
    (output / f"snapshot-{population}-{changed}{suffix}.json").write_text(
        json.dumps(
            {
                "population": population,
                "changed": changed,
                "transition": transition,
                "windows": windows,
                "sql_executions": dict(operations),
                "affected_rows": dict(affected_rows),
                "unknown_rowcount_executions": dict(unknown_rowcounts),
                "select_executions": len(queries),
                "history_select_executions": len(history_queries),
                "revision_select_executions": len(revision_queries),
                "snapshot_serializations": len(sizes),
                "snapshot_bytes_p50": median(sizes),
                "snapshot_bytes_p95": ordered[
                    max(0, (len(ordered) * 95 + 99) // 100 - 1)
                ],
                "snapshot_bytes_max": max(sizes),
                "coordinator_document_bytes_peak": normalized_peak,
                "tracemalloc_peak_bytes": peak,
            },
            indent=2,
        )
        + "\n"
    )


def test_revision_lookup_is_index_backed_for_retained_revisions(world):
    db, _factory, actor, source, _domains = world
    kind = db.scalars(select(AssetType).where(AssetType.code == "table")).one()
    asset = Asset(asset_type_id=kind.id, source_system_id=source.id, name="indexed")
    db.add(asset)
    db.commit()
    plans = {}
    for version in range(12):
        set_audit_actor(db, actor)
        history_service.stage_existing(db, asset)
        asset.name = f"indexed-{version}"
        history_service.finalize_history_unit(db)
        db.commit()
        if version in (0, 11):
            plans[str(version + 1)] = db.scalar(
                text("EXPLAIN (FORMAT JSON) " + history_service._LATEST.text),
                {"asset_ids": [asset.id]},
            )
    # More than one thousand rows makes the unique index a realistic alternative to scanning snapshots.
    db.execute(
        text("""
INSERT INTO asset_history (
 asset_id,revision_number,schema_version,previous_state_json,changed_fields_json,
 change_source,change_category,actor_kind,actor_id,user_id,agent_id,application_id,
 on_behalf_of_user_id,operation_id,provenance_json
)
SELECT asset_id, revision_number + copies.n * 12,schema_version,
 previous_state_json,changed_fields_json,change_source,change_category,
 actor_kind,actor_id,user_id,agent_id,application_id,on_behalf_of_user_id,
 operation_id,provenance_json
FROM asset_history CROSS JOIN generate_series(1,100) AS copies(n)
WHERE asset_id=:target_id
"""),
        {"target_id": asset.id},
    )
    db.commit()
    plan = db.scalar(
        text("EXPLAIN (FORMAT JSON) " + history_service._LATEST.text),
        {"asset_ids": [asset.id]},
    )
    serialized = json.dumps(plan)
    assert "uq_asset_history_asset_revision" in serialized
    assert "Index" in serialized
    plans["1212"] = plan
    output = (
        Path(__file__).resolve().parents[3] / "test-results" / "asset-history-phase2"
    )
    output.mkdir(parents=True, exist_ok=True)
    (output / "revision-lookup-plans.json").write_text(
        json.dumps(plans, indent=2) + "\n"
    )
