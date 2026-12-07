"""Repeatable local HTTP/PostgreSQL workload; timings do not predict production network speed."""

import hashlib
import json
import logging
import os
import resource
import time
import tracemalloc
from pathlib import Path

from sqlalchemy import event, func, select

from app.assets.model import Asset, AssetAttributeValue, AssetRelationship
from app.audit.model import AuditRecord, AuditRecordSubject
from app.core.database.session import engine
from app.source_systems.scan_model import DiscoveredContainer
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    item,
    provider,
    scan,
)
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    pytestmark as pytestmark,
)
from tests.connectors.unity_catalog.test_unity_identity_mysql import world as world


def fixture_tables():
    # Wide physical tables and views share stable provider assertions across every measurement.
    return [
        item(
            name,
            f"{catalog}:{schema}:{name}",
            kind,
            catalog=catalog,
            schema=schema,
            columns=[
                {
                    "name": f"field_{position:03d}",
                    "type_name": "LONG",
                    "type_text": "bigint",
                    "nullable": position != 0,
                    "position": position,
                    "comment": "Synthetic benchmark field",
                }
                for position in range(width)
            ],
        )
        for catalog in ("main", "secondary")
        for schema in ("sales", "moved")
        for name, kind, width in (
            ("narrow", "EXTERNAL", 16),
            ("wide", "EXTERNAL", 80),
            ("report", "VIEW", 16),
        )
    ]


def inventory(world):
    # Normalize source-local paths so separate isolated rehearsals can compare the same business facts.
    records = assets(world)
    by_id = {row.id: row.external_id for row in records}
    db = world[0]
    payload = {
        "assets": sorted(
            [
                row.external_id,
                (row.external_qualified_name or "")
                .partition("://")[2]
                .partition("/")[2],
                row.name,
                row.asset_type.code,
                row.status,
                row.description,
                row.metadata_json,
                "override"
                if row.effective_data_domain_id == world[4][1].id
                else "default",
            ]
            for row in records
        ),
        "attributes": sorted(
            [
                by_id[value.asset_id],
                value.attribute_type.code,
                value.position,
                str(value.value_string),
                str(value.value_text),
                str(value.value_integer),
                str(value.value_decimal),
                str(value.value_boolean),
                str(value.value_json),
            ]
            for value in db.scalars(
                select(AssetAttributeValue).where(
                    AssetAttributeValue.asset_id.in_(by_id)
                )
            )
        ),
        "relationships": sorted(
            [
                by_id[edge.source_asset_id],
                by_id[edge.target_asset_id],
                edge.relationship_type.code,
            ]
            for edge in db.scalars(
                select(AssetRelationship).where(
                    AssetRelationship.source_asset_id.in_(by_id)
                )
            )
        ),
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True)
        .replace(world[3].code, "benchmark_source")
        .encode()
    ).hexdigest()


def explain_queries(world):
    # Safe SELECT plans use the application's actual source/locator and imported-parent predicates.
    db = world[0]
    target = next(row for row in assets(world) if row.asset_type.code == "table")
    queries = {
        "case_sensitive_locator": select(Asset).where(
            Asset.source_system_id == world[3].id,
            Asset.external_qualified_name.collate("C")
            == target.external_qualified_name,
        ),
        "inventory_imported_parent": select(DiscoveredContainer).where(
            DiscoveredContainer.source_system_id == world[3].id,
            DiscoveredContainer.imported_asset_id == target.id,
        ),
    }
    result = {}
    for name, query in queries.items():
        compiled = query.compile(dialect=engine.dialect)
        result[name] = (
            db.connection()
            .exec_driver_sql(
                "EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + str(compiled),
                compiled.params,
            )
            .scalar_one()
        )
    return result


def measured_scan(world, state):
    # Count executed statements without retaining SQL, parameters, provider URLs or pagination tokens.
    measurements = {"sql_count": 0, "sql_seconds": 0.0, "write_statements": 0}
    db = world[0]
    audit_models = (AuditRecord, AuditRecordSubject)
    audit_before = [
        db.scalar(select(func.count()).select_from(model)) for model in audit_models
    ]

    def before(connection, cursor, statement, parameters, context, executemany):
        # Each statement owns one timer; this fixture uses the ordinary synchronous execution path.
        connection.info["unity_benchmark_started"] = time.perf_counter()
        measurements["sql_count"] += 1
        measurements["write_statements"] += statement.lstrip().split(None, 1)[
            0
        ].upper() in {"INSERT", "UPDATE", "DELETE"}

    def after(connection, cursor, statement, parameters, context, executemany):
        # Driver execution time excludes result processing and ORM work, which remain in elapsed time.
        measurements["sql_seconds"] += time.perf_counter() - connection.info.pop(
            "unity_benchmark_started"
        )

    summaries: list[dict[str, object]] = []

    class SummaryHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            # Retain only the scan's bounded safe aggregate, never arbitrary logs or provider messages.
            value = getattr(record, "scan_telemetry", None)
            if isinstance(value, dict):
                summaries.append(value)

    telemetry_logger = logging.getLogger("app.source_systems.telemetry")
    previous_level = telemetry_logger.level
    handler = SummaryHandler()
    telemetry_logger.setLevel(logging.INFO)
    telemetry_logger.addHandler(handler)
    requests_before = len(state["requests"])
    event.listen(engine, "before_cursor_execute", before)
    event.listen(engine, "after_cursor_execute", after)
    tracemalloc.start()
    started = time.perf_counter()
    try:
        result = scan(world)
        measurements["elapsed_seconds"] = time.perf_counter() - started
        measurements["python_peak_bytes"] = tracemalloc.get_traced_memory()[1]
    finally:
        telemetry_logger.removeHandler(handler)
        telemetry_logger.setLevel(previous_level)
        tracemalloc.stop()
        event.remove(engine, "before_cursor_execute", before)
        event.remove(engine, "after_cursor_execute", after)
    assert result.status == "succeeded"
    # Include every audit record and subject link, so changed business metadata cannot silently create receipts.
    audit_after = [
        db.scalar(select(func.count()).select_from(model)) for model in audit_models
    ]
    assert audit_after == audit_before
    return {
        **measurements,
        "telemetry": summaries[-1] if summaries else None,
        "request_count": len(state["requests"]) - requests_before,
        "process_peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "observed": result.assets_discovered,
        "created": result.assets_created,
        "changed": result.assets_updated,
        "unchanged": result.assets_unchanged,
        "missing": result.assets_marked_missing,
        "audit_records_created": audit_after[0] - audit_before[0],
        "audit_subjects_created": audit_after[1] - audit_before[1],
    }


def test_repeatable_wide_table_scan_benchmark(world):
    # Identical and changed inputs exercise the same real queue, worker, mapping, lineage and audit services.
    with provider(world) as state:
        state["rows"] = fixture_tables()
        baseline = measured_scan(world, state)
        plans = explain_queries(world)
        for key, index in [
            ("case_sensitive_locator", "ix_asset_source_locator_c"),
            ("inventory_imported_parent", "ix_discovered_container_source_imported"),
        ]:
            # This representative selective fixture must exercise each matching access path, without forcing planner settings.
            pending = [plans[key][0]["Plan"]]
            selected = set()
            indexed_conditions = []
            while pending:
                node = pending.pop()
                selected.add(node.get("Index Name"))
                if node.get("Index Name"):
                    indexed_conditions.append(node.get("Index Cond", ""))
                pending.extend(node.get("Plans", []))
            if key == "inventory_imported_parent":
                # Either selective predicate can locate the parent; the optimizer may choose among matching indexes.
                assert any(
                    "imported_asset_id" in condition or "source_system_id" in condition
                    for condition in indexed_conditions
                )
                assert plans[key][0]["Plan"]["Actual Rows"] == 1
            else:
                assert index in selected
        identities = {asset.external_id: asset.id for asset in assets(world)}
        first = inventory(world)
        repeated = measured_scan(world, state)
        assert inventory(world) == first
        assert repeated["created"] == repeated["changed"] == repeated["missing"] == 0
        assert (
            baseline["observed"] == baseline["created"] == repeated["unchanged"] == 466
        )
        columns = state["rows"][0]["columns"]
        assert isinstance(columns, list)
        columns[0]["comment"] = "Changed synthetic benchmark field"
        changed = measured_scan(world, state)
        assert changed["created"] == changed["missing"] == 0
        assert changed["changed"] == 1
        assert {asset.external_id: asset.id for asset in assets(world)} == identities
        final = inventory(world)
        assert final != first
    destination = os.getenv("UNITY_SCAN_BENCHMARK_OUTPUT")
    if destination:
        # Only an explicitly requested artifact persists beyond the fixture-owned PostgreSQL schema.
        Path(destination).write_text(
            json.dumps(
                {
                    "fixture": "two catalogs, four schemas, eight physical tables, four views, 448 columns",
                    "network": "disposable local HTTP provider; no injected latency",
                    "measurement": "tracemalloc enabled equally in before/after; process RSS high-water mark is cumulative",
                    "initial": baseline,
                    "unchanged": repeated,
                    "changed": changed,
                    "query_plans": plans,
                    "initial_fingerprint": first,
                    "changed_fingerprint": final,
                },
                indent=2,
            )
            + "\n"
        )

        # Existing E2E artifacts now always receive an analysis companion; absent old metrics stay explicit.
        from app.source_systems.benchmark_reporting import analyze_run
        from app.source_systems.model import SourceSystemSyncRun

        directory = Path(destination).parent / "performance"
        validity = directory / "fixture-validity.json"
        directory.mkdir(parents=True, exist_ok=True)
        validity.write_text(
            json.dumps(
                {
                    "passed": True,
                    "assertions": "exact identities, metadata and retained relationships",
                }
            )
        )
        db = world[0]
        runs = list(
            db.scalars(
                select(SourceSystemSyncRun)
                .where(SourceSystemSyncRun.source_system_id == world[3].id)
                .order_by(SourceSystemSyncRun.id)
            )
        )
        # The fixture disables the automatic background sink; persist its already-captured summaries explicitly.
        from app.source_systems.telemetry_model import ScanTelemetryRecord

        for run, measurement in zip(
            runs[-3:], (baseline, repeated, changed), strict=True
        ):
            summary = measurement.get("telemetry")
            assert isinstance(summary, dict) and summary.get("run_id") == run.id
            db.add(
                ScanTelemetryRecord(
                    run_id=run.id,
                    producer="fixture-benchmark",
                    summary={
                        "version": 2,
                        "captured_at": summary["captured_at"],
                        "roles": {"scanner": summary},
                        "execution_contracts": [
                            summary.get("comparison", {}).get("execution_settings", {})
                        ],
                    },
                )
            )
        db.commit()
        for run, scenario in zip(
            runs[-3:], ("initial", "unchanged", "incremental"), strict=True
        ):
            analyze_run(
                db,
                run.id,
                directory,
                dataset="wide-table-fixture-v1",
                scenario=scenario,
                validity=validity,
                raw_evidence=destination,
            )
