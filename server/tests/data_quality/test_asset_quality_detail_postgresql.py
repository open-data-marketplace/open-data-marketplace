"""Verify physical Asset detail scopes and truthful bounded observation history."""

from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import event, select

from app.assets.model import (
    Asset,
    AssetRelationship,
    AssetRelationshipTypeConstraint,
    AssetType,
)
from app.core.database.session import engine
from app.data_quality import service
from app.data_quality.model import (
    DataQualityExecution,
    DataQualityResult,
)
from tests.core.test_access_modes_mysql import catalogue as catalogue
from tests.data_quality.test_data_quality_hierarchy_mysql import NOW, check
from tests.data_quality.test_data_quality_hierarchy_mysql import tree as tree

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql" or engine.url.database != "marketplace_test",
    reason="requires isolated PostgreSQL marketplace_test",
)


@pytest.fixture
def physical_tree(tree, monkeypatch):
    # Canonical Column identity is its metamodel code, independent of display names.
    client, db, assets, types, contains, flow = tree
    column_type = db.scalar(select(AssetType).where(AssetType.code == "column"))
    assert column_type is not None
    for name in ("column", "column2", "unrelated"):
        assets[name].asset_type_id = column_type.id
        assets[name].name = "Duplicated column name"
    db.add(
        AssetRelationshipTypeConstraint(
            relationship_type_id=contains.id,
            source_asset_type_id=types["table"].id,
            target_asset_type_id=column_type.id,
        )
    )
    empty = Asset(name="No checks", asset_type_id=column_type.id, origin="manual")
    db.add(empty)
    db.flush()
    assets["no_checks"] = empty
    db.add(
        AssetRelationship(
            relationship_type_id=contains.id,
            source_asset_id=assets["table"].id,
            target_asset_id=empty.id,
        )
    )
    db.flush()

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.replace(tzinfo=tz)

    monkeypatch.setattr(service, "datetime", FixedDateTime)
    return client, db, assets, contains


def test_direct_column_mixed_scopes_and_invalid_containment(physical_tree):
    # Table, sibling Columns, and invalid links must not be confused by names.
    client, db, assets, contains = physical_tree
    direct = check(db, assets["table"], "warn")
    column = check(db, assets["column"], "pass")
    sibling = check(db, assets["column2"], "fail")
    check(db, assets["unrelated"], "fail")
    check(db, assets["invalid"], "fail")
    db.flush()
    assert service.list_checks(db, asset_id=assets["table"].id).total == 1
    page = service.list_checks(
        db, asset_id=assets["table"].id, include_descendants=True
    )
    assert {row.id for row in page.items} == {direct.id, column.id}
    assert page.summary.active_checks == 2
    assert page.summary.warned_checks == page.summary.passed_checks == 1
    columns = service.list_checks(
        db,
        asset_id=assets["database"].id,
        include_descendants=True,
        check_level="column",
    )
    assert {row.id for row in columns.items} == {column.id, sibling.id}
    assert all(
        row.asset and row.asset.asset_type_code == "column" for row in columns.items
    )
    assert (
        service.list_checks(
            db, asset_id=assets["column"].id, check_level="column"
        ).total
        == 1
    )
    assert (
        service.list_checks(
            db, asset_id=assets["no_checks"].id, check_level="column"
        ).total
        == 0
    )
    assert (
        service.list_checks(
            db,
            asset_id=assets["table"].id,
            include_descendants=True,
            check_level="direct",
        ).total
        == 1
    )
    filtered = service.list_checks(
        db,
        asset_id=assets["table"].id,
        include_descendants=True,
        latest_outcome="pass",
        offset=0,
        limit=1,
    )
    assert filtered.total == filtered.summary.passed_checks == 1
    response = client.get(
        "/data-quality/checks",
        params={
            "asset_id": assets["table"].id,
            "include_descendants": True,
            "check_level": "column",
        },
    )
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["total"] == 1
    contains.is_active = False
    db.flush()
    assert (
        service.list_checks(
            db, asset_id=assets["table"].id, include_descendants=True
        ).total
        == 1
    )


def test_scoped_shared_executions_keep_raw_outcomes_separate_from_run_failure(
    physical_tree,
):
    # A failed observation may report passing measurements without representing a successful run.
    _, db, assets, _ = physical_tree
    checks = [check(db, assets[name], None) for name in ("table", "column", "column2")]
    run = DataQualityExecution(
        execution_status="failed",
        execution_kind="observation",
        started_at=NOW,
        completed_at=NOW,
    )
    db.add(run)
    db.flush()
    for row, outcome in zip(checks, ("warn", "pass", "fail"), strict=True):
        db.add(
            DataQualityResult(
                check_id=row.id,
                execution_id=run.id,
                outcome=outcome,
                record_status="current",
                executed_at=NOW,
            )
        )
    db.flush()
    scoped = service.list_executions(
        db, asset_id=assets["table"].id, include_descendants=True
    ).items[0]
    assert {result.check_id for result in scoped.results} == {
        row.id for row in checks[:2]
    }
    assert scoped.execution_kind == "observation"
    assert scoped.execution_status == "failed"
    assert (
        scoped.total_checks,
        scoped.passed_checks,
        scoped.warned_checks,
        scoped.failed_checks,
    ) == (2, 1, 1, 0)
    assert (
        service.list_executions(db, asset_id=assets["column"].id).items[0].total_checks
        == 1
    )
    assert service.read_execution(db, run.id).total_checks == 3
    assert service.list_executions(db).items[0].failed_checks == 1
    assert len(run.results) == 3


def observation(
    db, row, at, outcome, *, status="completed", current=False, complete=True
):
    # Each stored observation is a distinct fact, including multiple facts on the same day.
    run = DataQualityExecution(
        execution_status=status,
        execution_kind="observation",
        started_at=at,
        completed_at=at if complete else None,
    )
    db.add(run)
    db.flush()
    result = DataQualityResult(
        check_id=row.id,
        execution_id=run.id,
        executed_at=at,
        outcome=outcome,
        record_status="current" if current else "archived",
        measured_value=Decimal("3.25"),
        threshold_json={"maximum": 4},
        measured_unit="rows",
    )
    db.add(result)
    db.flush()
    return result


def test_daily_actual_history_missing_days_and_technical_errors(physical_tree):
    # Daily history ranks real results, including archived observations, without synthetic repeats.
    _, db, assets, _ = physical_tree
    direct = check(db, assets["table"], None)
    column = check(db, assets["column"], None)
    sibling = check(db, assets["column2"], None)
    inactive = check(db, assets["table"], None, status="deprecated")
    observation(db, direct, NOW - timedelta(days=4), "fail")
    observation(db, direct, NOW - timedelta(days=4, hours=-1), "pass")
    observation(db, column, NOW - timedelta(days=4), "warn")
    observation(db, direct, NOW - timedelta(days=2), "pass", status="failed")
    observation(
        db, column, NOW - timedelta(days=2), "pass", status="running", complete=False
    )
    observation(db, sibling, NOW - timedelta(days=2), "fail")
    observation(db, inactive, NOW - timedelta(days=2), "fail")
    observation(db, direct, NOW - timedelta(days=1), "warn", status="cancelled")
    observation(db, column, NOW - timedelta(days=1), "pass", complete=False)
    observation(db, direct, NOW, "fail", current=True)
    observation(db, column, NOW, "error", current=True)
    trend = service.read_quality_trend(
        db, asset_id=assets["table"].id, include_descendants=True, days=5
    )
    assert len(trend.outcomes) == 5
    assert trend.outcomes[0].passed_checks == trend.outcomes[0].warned_checks == 1
    assert sum(trend.outcomes[1].model_dump(exclude={"date"}).values()) == 0
    assert trend.outcomes[2].error_checks == trend.outcomes[2].missing_checks == 1
    assert trend.outcomes[2].failed_checks == 0
    assert trend.outcomes[3].error_checks == trend.outcomes[3].missing_checks == 1
    assert trend.outcomes[4].failed_checks == trend.outcomes[4].error_checks == 1
    assert all(point.average_score is None for point in trend.points)
    direct_trend = service.read_quality_trend(db, asset_id=assets["table"].id, days=5)
    assert direct_trend.outcomes[0].warned_checks == 0
    assert service.read_quality_trend(db, days=5).outcomes == []
    latest = service.list_checks(db, asset_id=assets["table"].id).items[0]
    assert latest.current_outcome == "fail"
    assert latest.latest_result and latest.latest_result.measured_value == Decimal(
        "3.25"
    )
    assert latest.latest_result.threshold_json == {"maximum": 4}


def test_effective_check_page_query_count_and_public_path_suppression(physical_tree):
    # A page across many Columns must use batched reads and keep anonymous connector paths private.
    _, db, assets, _ = physical_tree
    for _ in range(12):
        check(db, assets["column"], "pass")
        check(db, assets["table"], "warn")
    assets["column"].external_qualified_name = "PRIVATE_PHYSICAL_PATH"
    db.flush()
    statements = []

    def capture(_connection, _cursor, statement, *_args):
        statements.append(statement)

    event.listen(db.get_bind(), "before_cursor_execute", capture)
    try:
        page = service.list_checks(
            db,
            asset_id=assets["table"].id,
            include_descendants=True,
            check_level="column",
            limit=5,
            include_qualified_name=False,
        )
        first_count = len(statements)
        statements.clear()
        larger = service.list_checks(
            db,
            asset_id=assets["table"].id,
            include_descendants=True,
            check_level="column",
            limit=12,
            include_qualified_name=False,
        )
    finally:
        event.remove(db.get_bind(), "before_cursor_execute", capture)
    assert first_count == len(statements)
    assert first_count <= 10
    assert page.total == page.summary.passed_checks == 12
    assert len(page.items) == 5 and len(larger.items) == 12
    assert all(row.asset_qualified_name is None for row in larger.items)
    assert (
        service.list_checks(
            db,
            asset_id=assets["table"].id,
            include_descendants=True,
            search="PRIVATE_PHYSICAL_PATH",
            include_qualified_name=False,
        ).total
        == 0
    )
    assert (
        service.list_checks(
            db,
            asset_id=assets["table"].id,
            include_descendants=True,
            search="PRIVATE_PHYSICAL_PATH",
            include_qualified_name=True,
        ).total
        == 12
    )


def test_recent_actual_results_sql_bounds_and_default_daily_behavior(physical_tree):
    # Recent history retains same-day observations and caps each Check before loading DTOs.
    _, db, assets, _ = physical_tree
    rows = [check(db, assets[name], None) for name in ("table", "column")]
    for row in rows:
        for index in range(12):
            observation(
                db,
                row,
                NOW - timedelta(minutes=12 - index),
                "pass",
                current=index == 11,
            )
        observation(db, row, NOW - timedelta(days=95), "fail")
    statements = []

    def capture(_connection, _cursor, statement, *_args):
        statements.append(statement)

    event.listen(db.get_bind(), "before_cursor_execute", capture)
    try:
        recent = service.read_check_trends(
            db, [row.id for row in rows], 30, recent_limit=8
        )
    finally:
        event.remove(db.get_bind(), "before_cursor_execute", capture)
    assert len(statements) == 2
    assert (
        "row_number() OVER (PARTITION BY data_quality_result.check_id ORDER BY"
        in statements[1]
    )
    assert "position <=" in statements[1]
    assert all(len(item.points) == 8 for item in recent.items)
    assert all(
        item.points
        == sorted(item.points, key=lambda point: (point.executed_at, point.id))
        for item in recent.items
    )
    assert all(
        point.execution_status == "completed" and point.execution_reference
        for item in recent.items
        for point in item.points
    )
    assert all(
        point.threshold_json == {"maximum": 4} and point.measured_unit == "rows"
        for item in recent.items
        for point in item.points
    )
    assert all(
        len(item.points) == 1
        for item in service.read_check_trends(db, [row.id for row in rows]).items
    )
    assert (
        len(service.read_check_trends(db, [rows[0].id], recent_limit=1).items[0].points)
        == 1
    )


@pytest.mark.parametrize(
    "path",
    [
        "/data-quality/checks?include_descendants=true",
        "/data-quality/checks?check_level=column",
        "/data-quality/checks?check_level=invalid&asset_id=1",
        "/data-quality/executions?include_descendants=true",
        "/data-quality/trend?include_descendants=true",
        "/data-quality/checks/trends?check_ids=1&recent_limit=0",
        "/data-quality/checks/trends?check_ids=1&recent_limit=9",
    ],
)
def test_scope_and_recent_limit_input_validation(physical_tree, path):
    # Optional detail selectors cannot silently broaden an unscoped catalogue request.
    client, _, _, _ = physical_tree
    assert client.get(path).status_code == 422
