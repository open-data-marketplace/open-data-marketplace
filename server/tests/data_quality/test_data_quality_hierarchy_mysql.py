"""Verify physical containment quality with real MySQL constraints and shared scoring."""

from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from app.assets.model import (
    Asset,
    AssetRelationship,
    AssetRelationshipType,
    AssetRelationshipTypeConstraint,
    AssetType,
)
from app.core.database.session import engine, get_db
from app.data_quality import hierarchy
from app.data_quality.model import (
    DataQualityAssessment,
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.main import app
from tests.core.test_access_modes_mysql import catalogue as catalogue

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL *_test database",
)
NOW = datetime(2026, 10, 28, 8)


@pytest.fixture
def tree(catalogue):
    client, ids = catalogue
    db: Session = app.dependency_overrides[get_db]()
    types = {
        name: AssetType(code=f"quality-{name}-{ids['user']}", name=name)
        for name in ("database", "schema", "table", "column")
    }
    db.add_all(types.values())
    contains = db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    assert contains is not None
    flow = AssetRelationshipType(
        code=f"quality-flow-{ids['user']}", name="Non-containment", is_active=True
    )
    db.add(flow)
    db.flush()
    for source, target in [
        ("database", "schema"),
        ("database", "table"),
        ("schema", "table"),
        ("table", "column"),
    ]:
        db.add(
            AssetRelationshipTypeConstraint(
                relationship_type_id=contains.id,
                source_asset_type_id=types[source].id,
                target_asset_type_id=types[target].id,
            )
        )
    assets = {
        name: Asset(
            name=f"Quality {name}", asset_type_id=types[kind].id, origin="manual"
        )
        for name, kind in [
            ("database", "database"),
            ("schema", "schema"),
            ("table", "table"),
            ("column", "column"),
            ("table2", "table"),
            ("column2", "column"),
            ("unrelated", "column"),
            ("invalid", "table"),
            ("empty", "schema"),
        ]
    }
    db.add_all(assets.values())
    db.flush()
    for source, target in [
        ("database", "schema"),
        ("schema", "table"),
        ("schema", "table2"),
        ("database", "table"),
        ("table", "column"),
        ("table2", "column2"),
        ("column", "invalid"),
    ]:
        db.add(
            AssetRelationship(
                relationship_type_id=contains.id,
                source_asset_id=assets[source].id,
                target_asset_id=assets[target].id,
            )
        )
    db.add(
        AssetRelationship(
            relationship_type_id=flow.id,
            source_asset_id=assets["table"].id,
            target_asset_id=assets["unrelated"].id,
        )
    )
    db.flush()
    return client, db, assets, types, contains, flow


def check(
    db: Session,
    asset: Asset,
    outcome: str | None = "pass",
    *,
    weight: str = "1",
    critical: bool = False,
    age: int = 0,
    run_status: str = "completed",
    status: str = "active",
):
    row = DataQualityCheck(
        asset_id=asset.id,
        name=f"Check {asset.name}",
        weight=Decimal(weight),
        severity="critical" if critical else "medium",
        status=status,
        freshness_interval_hours=24,
    )
    db.add(row)
    db.flush()
    if outcome is not None:
        at = NOW - timedelta(hours=age)
        run = DataQualityExecution(
            execution_status=run_status, started_at=at, completed_at=at
        )
        db.add(run)
        db.flush()
        db.add(
            DataQualityResult(
                check_id=row.id,
                execution_id=run.id,
                outcome=outcome,
                record_status="current",
                executed_at=at,
            )
        )
        db.flush()
    return row


def test_column_table_schema_database_weights_and_diamond_deduplication(tree):
    _, db, assets, _, _, _ = tree
    check(db, assets["table"], "warn", weight="2")
    check(db, assets["column"], "pass", weight="3")
    check(db, assets["column2"], "fail")
    check(db, assets["schema"], "pass")
    check(db, assets["database"], "pass")
    check(db, assets["unrelated"], "fail", critical=True)
    check(db, assets["invalid"], "fail", critical=True)
    before = db.scalar(select(func.count()).select_from(DataQualityAssessment))
    column = hierarchy.read_asset_aggregate(db, assets["column"].id, now=NOW)
    assert column.aggregation_type == "direct" and column.score == Decimal("100")
    table = hierarchy.read_asset_aggregate(db, assets["table"].id, now=NOW)
    assert table.score == Decimal("80") and table.rag_status == "amber"
    assert table.total_checks == 2 and table.direct.score == Decimal("50")
    schema = hierarchy.read_asset_aggregate(db, assets["schema"].id, now=NOW)
    assert schema.score == Decimal("71.43")
    assert schema.total_checks == 4
    database = hierarchy.read_asset_aggregate(
        db, assets["database"].id, now=NOW, limit=2
    )
    assert database.score == Decimal("75")
    assert database.total_checks == 5
    assert database.contributing_descendant_assets == 4
    assert database.descendant_assets == 5
    assert len(database.assets) == 2
    page2 = hierarchy.read_asset_aggregate(
        db, assets["database"].id, now=NOW, offset=2, limit=2
    )
    assert not {row.asset_id for row in database.assets} & {
        row.asset_id for row in page2.assets
    }
    assert db.scalar(select(func.count()).select_from(DataQualityAssessment)) == before
    assert not db.new and not db.dirty


def test_descendant_only_partial_coverage_errors_staleness_and_critical_override(tree):
    _, db, assets, _, _, _ = tree
    check(db, assets["column"], "pass", weight="100")
    check(db, assets["column2"], "fail", critical=True)
    check(db, assets["table"], "error")
    check(db, assets["table"], None)
    check(db, assets["table2"], "pass", age=25)
    check(db, assets["table2"], "pass", run_status="running")
    check(db, assets["table2"], "pass", run_status="failed")
    check(db, assets["table2"], "fail", status="inactive", critical=True)
    summary = hierarchy.read_asset_aggregate(db, assets["database"].id, now=NOW)
    assert summary.score == Decimal("99.01") and summary.rag_status == "red"
    assert summary.critical_failure
    assert summary.coverage == Decimal("28.57")
    assert summary.total_checks == 7
    assert summary.error_checks == 2 and summary.missing_checks == 3
    assert summary.direct.score is None and summary.direct.total_checks == 0
    assert summary.aggregation_type == "aggregated"
    assert summary.latest_execution_at == NOW


def test_cycles_type_constraints_inactive_contains_and_lifecycle_eligibility(tree):
    _, db, assets, types, contains, _ = tree
    check(db, assets["column"], "pass")
    check(db, assets["column2"], "fail")
    # Existing quality reads include all lifecycle states; these do not erase evidence.
    assets["column"].status = "missing"
    assets["column2"].status = "archived"
    assets["table2"].status = "deprecated"
    db.add(
        AssetRelationshipTypeConstraint(
            relationship_type_id=contains.id,
            source_asset_type_id=types["column"].id,
            target_asset_type_id=types["database"].id,
        )
    )
    db.add(
        AssetRelationship(
            relationship_type_id=contains.id,
            source_asset_id=assets["column"].id,
            target_asset_id=assets["database"].id,
        )
    )
    db.flush()
    summary = hierarchy.read_asset_aggregate(db, assets["database"].id, now=NOW)
    assert summary.total_checks == 2 and summary.score == Decimal("50")
    assert summary.descendant_assets == 5
    contains.is_active = False
    db.flush()
    summary = hierarchy.read_asset_aggregate(db, assets["database"].id, now=NOW)
    assert summary.total_checks == 0 and summary.score is None
    assert summary.rag_status == "unknown" and summary.coverage == 0


def test_empty_hierarchy_api_visibility_pagination_and_no_writes(tree):
    client, db, assets, _, _, _ = tree
    for prefix in ("/api", "/api/public"):
        response = client.get(
            f"{prefix}/assets/{assets['empty'].id}/data-quality/aggregate"
        )
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        body = response.json()
        assert body["score"] is None and body["rag_status"] == "unknown"
        assert body["total_checks"] == 0 and body["contributing_assets"] == 0
        assert body["aggregation_type"] == "direct"
        assert (
            client.get(
                f"{prefix}/assets/{assets['empty'].id}/data-quality/aggregate?offset=-1"
            ).status_code
            == 422
        )
        assert (
            client.get(
                f"{prefix}/assets/{assets['empty'].id}/data-quality/aggregate?limit=101"
            ).status_code
            == 422
        )
        assert (
            client.get(f"{prefix}/assets/2147483647/data-quality/aggregate").status_code
            == 404
        )


def test_insufficient_evidence_is_unknown_even_with_a_numeric_score(tree):
    _, db, assets, _, _, _ = tree
    check(db, assets["column"], "pass")
    check(db, assets["column"], None)
    summary = hierarchy.read_asset_aggregate(db, assets["table"].id, now=NOW)
    assert summary.score == Decimal("100")
    assert summary.coverage == Decimal("50") and summary.rag_status == "unknown"
    assert summary.direct.score is None and summary.direct.total_checks == 0
    assert summary.aggregation_type == "aggregated"


def test_batched_query_budget_is_per_level_not_per_asset(tree):
    _, db, assets, types, contains, _ = tree
    children = [
        Asset(
            name=f"Wide column {index}",
            asset_type_id=types["column"].id,
            origin="manual",
        )
        for index in range(120)
    ]
    db.add_all(children)
    db.flush()
    db.add_all(
        [
            AssetRelationship(
                relationship_type_id=contains.id,
                source_asset_id=assets["table"].id,
                target_asset_id=child.id,
            )
            for child in children
        ]
    )
    db.flush()
    check(db, children[-1], "pass")
    statements = []

    def record(_connection, _cursor, statement, _parameters, _context, _many):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        summary = hierarchy.read_asset_aggregate(db, assets["database"].id, now=NOW)
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert summary.total_checks == 1
    assert len(statements) <= 8
    assert all(
        statement.lstrip().upper().startswith("SELECT") for statement in statements
    )


def test_hierarchy_bounds_fail_explicitly_instead_of_returning_partial_quality(
    tree, monkeypatch
):
    _, db, assets, _, _, _ = tree
    monkeypatch.setattr(hierarchy, "MAX_HIERARCHY_ASSETS", 2)
    with pytest.raises(HTTPException, match="Asset limit") as error:
        hierarchy.read_asset_aggregate(db, assets["database"].id, now=NOW)
    assert error.value.status_code == 422
    monkeypatch.setattr(hierarchy, "MAX_HIERARCHY_ASSETS", 10_000)
    monkeypatch.setattr(hierarchy, "MAX_HIERARCHY_LEVELS", 1)
    with pytest.raises(HTTPException, match="depth limit"):
        hierarchy.read_asset_aggregate(db, assets["database"].id, now=NOW)
