"""Small rollback-only read measurements on isolated PostgreSQL; no resets or query rewrites."""

import json
import os
from pathlib import Path
from time import perf_counter

import pytest
from sqlalchemy import event

from app.core.database.session import engine
from app.data_quality.model import DataQualityCheck
from app.mcp import navigation as nav
from tests.mcp.test_mcp_quality_issue_navigation_mysql import (
    quality_world as quality_world,
)
from tests.mcp.test_mcp_relationships_mysql import world as world

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL ending in _test; rollback-only, sequential",
)


def test_bounded_quality_query_measurements(quality_world):
    # Representative check fan-out reuses existing ORM fixtures and checked navigation services.
    w, assets, checks, _runs, _case = quality_world
    asset_id, check_id = assets[0].id, checks[0].id
    w.db.add_all(
        [
            DataQualityCheck(
                asset_id=asset_id,
                name=f"Synthetic-{i}",
                provider="local",
                status="active",
            )
            for i in range(5)
        ]
    )
    w.db.flush()
    rows = []
    captured = []

    def measure(operation, limit, callback):
        # Count SELECTs only, with cold identity maps; fixture writes are outside measurement.
        w.db.expire_all()
        statements = []

        def count(_connection, _cursor, statement, parameters, _context, _many):
            if statement.lstrip().upper().startswith("SELECT"):
                statements.append((statement, parameters))

        connection = w.db.connection()
        event.listen(connection, "before_cursor_execute", count)
        started = perf_counter()
        try:
            response = callback()
        finally:
            elapsed = (perf_counter() - started) * 1000
            event.remove(connection, "before_cursor_execute", count)
        rows.append(
            {
                "operation": operation,
                "limit": limit,
                "returned": len(response.items),
                "sql_statements": len(statements),
                "elapsed_ms": round(elapsed, 3),
                "payload_bytes": len(response.model_dump_json().encode()),
                "complete": response.complete,
            }
        )
        captured.extend(statements)
        return response

    # Eager-loaded check pages should not add one query for each additional configured check.
    for size in (1, 6):
        response = measure(
            "list_checks",
            size,
            lambda size=size: nav.list_checks(
                w.db,
                w.admin,
                nav.QualityChecksInput(data_asset_id=asset_id, limit=size),
            ),
        )
        assert len(response.items) == size
    assert rows[1]["sql_statements"] <= rows[0]["sql_statements"]
    for size in (1, 2):
        response = measure(
            "check_history",
            size,
            lambda size=size: nav.check_history(
                w.db,
                w.admin,
                nav.QualityHistoryInput(data_quality_check_id=check_id, limit=size),
            ),
        )
        assert len(response.items) == size
        assert all(item.check_id == check_id for item in response.items)

    # Explain the actual bounded SELECT shape using bound parameters; no interpolated sample values.
    statement, parameters = next(
        (s, p)
        for s, p in captured
        if s.startswith("SELECT data_quality_check.id") and "LIMIT" in s
    )
    plan = (
        w.db.connection()
        .exec_driver_sql("EXPLAIN " + statement, parameters)
        .mappings()
        .all()
    )
    artifact = {
        "database": "isolated PostgreSQL _test; synthetic rollback fixture",
        "measurements": rows,
        "explain": [
            {
                k: row.get(k)
                for k in ("table", "type", "possible_keys", "key", "rows", "Extra")
            }
            for row in plan
        ],
    }
    if destination := os.environ.get("MARKETPLACE_DB_EVALUATION_REPORT"):
        path = Path(destination)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(artifact, indent=2, default=str) + "\n")
