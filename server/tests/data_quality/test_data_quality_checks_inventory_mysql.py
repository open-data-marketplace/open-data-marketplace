"""Exercise check-centric reads and bounded evidence against isolated PostgreSQL."""

from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import event, select

from app.core.database.session import engine
from app.data_quality import service
from app.data_quality.model import (
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.data_quality.schemas import DataQualityCheckSort
from app.data_quality.scoring import classify_check_result
from app.domains.model import Domain
from app.source_systems.model import SourceSystem
from tests.core.test_access_modes_mysql import catalogue as catalogue
from tests.data_quality.test_data_quality_hierarchy_mysql import NOW, check
from tests.data_quality.test_data_quality_hierarchy_mysql import tree as tree

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL *_test database",
)


@pytest.fixture(autouse=True)
def scoring_time(monkeypatch):
    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.replace(tzinfo=tz)

    monkeypatch.setattr(service, "datetime", FixedDateTime)


def test_filters_search_domain_resolution_sorting_and_summary_reconcile(tree):
    client, db, assets, types, _, _ = tree
    owner_id = db.scalar(select(Domain.functional_owner_id))
    assert owner_id is not None
    domain = Domain(
        name="Quality Customer",
        description="Customer check scope",
        functional_owner_id=owner_id,
    )
    db.add(domain)
    db.flush()
    source = SourceSystem(
        name=f"Quality CRM {domain.id}",
        code=f"quality-crm-{domain.id}",
        source_type="mysql",
        data_domain_id=domain.id,
    )
    shared = SourceSystem(
        name=f"Quality Shared {domain.id}",
        code=f"quality-shared-{domain.id}",
        source_type="mysql",
    )
    db.add_all([source, shared])
    db.flush()
    assets["table"].source_system_id = source.id
    assets["table"].external_qualified_name = "PRIVATE_QUALIFIED_CUSTOMERS"
    assets["column"].source_system_id = shared.id
    rows = []
    for index, outcome in enumerate(["pass", "warn", "fail", "error", None]):
        row = check(db, assets["table"], outcome)
        row.name = f"Customer check {index}"
        row.check_type = "completeness" if index % 2 == 0 else "uniqueness"
        row.description = f"Description {index}"
        row.severity = "critical" if index == 2 else "medium"
        rows.append(row)
    check(db, assets["column"], "pass")
    check(db, assets["table"], "fail", age=25)
    check(db, assets["table"], "pass", status="deprecated")
    db.flush()
    page = service.list_checks(db, status="active", data_domain_id=domain.id)
    assert page.total == 6
    assert page.summary.model_dump() == {
        "active_checks": 6,
        "passed_checks": 1,
        "warned_checks": 1,
        "failed_checks": 1,
        "error_checks": 1,
        "missing_checks": 2,
    }
    assert all(
        row.asset is not None and row.asset.data_domain_id == domain.id
        for row in page.items
    )
    assert (
        service.list_checks(
            db,
            status="active",
            source_system_id=source.id,
            asset_type_id=types["column"].id,
        ).total
        == 0
    )
    for found, expected in [
        (
            service.list_checks(
                db, status="active", data_domain_id=domain.id, search="Description 2"
            ),
            [rows[2].id],
        ),
        (
            service.list_checks(
                db, status="active", data_domain_id=domain.id, severity="critical"
            ),
            [rows[2].id],
        ),
        (
            service.list_checks(
                db, status="active", data_domain_id=domain.id, latest_outcome="fail"
            ),
            [rows[2].id],
        ),
        (
            service.list_checks(
                db, status="active", data_domain_id=domain.id, check_type="uniqueness"
            ),
            [rows[1].id, rows[3].id],
        ),
    ]:
        assert [row.id for row in found.items] == expected
    assert (
        service.list_checks(
            db, search="Quality table", status="active", data_domain_id=domain.id
        ).total
        == 6
    )
    assert (
        service.list_checks(
            db,
            search="PRIVATE_QUALIFIED_CUSTOMERS",
            status="active",
            include_qualified_name=False,
        ).total
        == 0
    )
    assert (
        service.list_checks(
            db, search="PRIVATE_QUALIFIED_CUSTOMERS", status="active"
        ).total
        == 6
    )
    shared_page = service.list_checks(db, source_system_id=shared.id)
    assert shared_page.items[0].asset is not None
    assert shared_page.items[0].asset.data_domain_id is None
    sorts: list[DataQualityCheckSort] = [
        "name",
        "outcome",
        "severity",
        "last_execution_at",
        "asset",
        "domain",
    ]
    for column in sorts:
        full = service.list_checks(
            db,
            status="active",
            data_domain_id=domain.id,
            sort_by=column,
            sort_direction="desc",
        )
        paged = [
            row.id
            for offset in range(0, 6, 2)
            for row in service.list_checks(
                db,
                status="active",
                data_domain_id=domain.id,
                sort_by=column,
                sort_direction="desc",
                offset=offset,
                limit=2,
            ).items
        ]
        assert paged == [row.id for row in full.items]
        assert len(set(paged)) == 6
    public = client.get(
        "/api/public/data-quality/checks",
        params={"data_domain_id": domain.id, "status": "active"},
    )
    assert public.status_code == 200, public.text
    assert public.headers["cache-control"] == "no-store"
    assert "PRIVATE_QUALIFIED_CUSTOMERS" not in public.text
    assert public.json()["summary"]["active_checks"] == public.json()["total"]
    assert "completeness" in public.json()["check_types"]


def test_sql_classification_matches_canonical_policy_before_pagination(tree):
    _, db, assets, _, _, _ = tree
    for outcome in ["pass", "warn", "fail", "error", None]:
        for status in ["completed", "failed", "cancelled", "running"]:
            for age in [0, 24, 25]:
                row = check(db, assets["table"], outcome, run_status=status, age=age)
                row.name = f"{outcome}-{status}-{age}"
    check(db, assets["table"], "fail", status="inactive")
    db.flush()
    all_rows = service.list_checks(
        db, asset_id=assets["table"].id, status="active", limit=100
    )
    expected: dict[str, set[int]] = {}
    for dto in all_rows.items:
        model = db.get(DataQualityCheck, dto.id)
        assert model is not None
        result = db.scalar(
            select(DataQualityResult).where(DataQualityResult.check_id == dto.id)
        )
        execution = (
            db.get(DataQualityExecution, result.execution_id) if result else None
        )
        state, _ = classify_check_result(model, result, execution, NOW)
        state = "not_evaluated" if state == "missing" else state
        assert dto.current_outcome == state
        expected.setdefault(state, set()).add(dto.id)
    for state, ids in expected.items():
        found = service.list_checks(
            db,
            asset_id=assets["table"].id,
            status="active",
            latest_outcome=state,
            limit=100,
        )
        assert {row.id for row in found.items} == ids
    assert all_rows.summary.active_checks == 60
    assert sum(all_rows.summary.model_dump().values()) == 120


def test_current_and_archived_evidence_batch_trends_and_history_window(tree):
    client, db, assets, _, _, _ = tree
    row = check(db, assets["table"], "warn")
    current = db.scalar(
        select(DataQualityResult).where(DataQualityResult.check_id == row.id)
    )
    assert current is not None
    current.measured_value = Decimal("91.2")
    current.measured_value_json = {"unit": "percent"}
    for age, hour, measured in [
        (1, 0, "90"),
        (1, 1, "89"),
        (7, 0, "80"),
        (31, 0, "70"),
        (91, 0, "60"),
    ]:
        at = NOW - timedelta(days=age, hours=hour)
        execution = DataQualityExecution(
            started_at=at,
            execution_status="completed",
            external_execution_id=f"run-{age}-{hour}",
        )
        db.add(execution)
        db.flush()
        db.add(
            DataQualityResult(
                check_id=row.id,
                execution_id=execution.id,
                outcome="fail",
                record_status="archived",
                executed_at=at,
                measured_value=Decimal(measured),
                measured_value_json={"unit": "percent"},
                threshold_json={"minimum": 95, "unit": "percent"},
                message="Persisted observation",
            )
        )
    structured = check(db, assets["column"], "pass")
    result = db.scalar(
        select(DataQualityResult).where(DataQualityResult.check_id == structured.id)
    )
    assert result is not None
    result.measured_value_json = {"segments": ["A", "B"]}
    db.flush()
    found = service.list_checks(db, asset_id=assets["table"].id).items[0]
    assert found.current_outcome == "warn"
    assert found.latest_result is not None and found.latest_result.outcome == "warn"
    trends = service.read_check_trends(db, [row.id, structured.id, row.id], 30)
    assert len(trends.items) == 2
    points = next(item.points for item in trends.items if item.check_id == row.id)
    assert [point.measured_value for point in points] == [
        Decimal("80"),
        Decimal("90"),
        Decimal("91.2"),
    ]
    assert points[0].execution_reference == "run-7-0"
    assert points[0].execution_status == "completed"
    non_numeric = next(
        item.points for item in trends.items if item.check_id == structured.id
    )
    assert non_numeric[0].measured_value is None
    assert non_numeric[0].measured_value_json == {"segments": ["A", "B"]}
    assert len(service.read_check_trends(db, [row.id], 90).items[0].points) == 4
    history, total = service.list_check_results(
        db, row.id, from_date=NOW - timedelta(days=30), sort_direction="asc", limit=2
    )
    assert total == 4
    assert [point.measured_value for point in history] == [Decimal("80"), Decimal("89")]
    history, total = service.list_check_results(db, row.id, offset=4)
    assert total == 6 and len(history) == 2
    for prefix in ["/api", "/api/public"]:
        response = client.get(
            f"{prefix}/data-quality/checks/trends",
            params={"check_ids": [row.id, structured.id]},
        )
        assert response.status_code == 200, response.text
        assert len(response.json()["items"]) == 2
        for params in [
            {"days": 91, "check_ids": row.id},
            {"check_ids": 0},
            {"check_ids": 2147483647},
        ]:
            assert client.get(
                f"{prefix}/data-quality/checks/trends", params=params
            ).status_code in {404, 422}
        assert (
            client.get(
                f"{prefix}/data-quality/checks/{row.id}/results",
                params={
                    "from_date": "2026-10-28T00:00:00Z",
                    "to_date": "2026-10-01T00:00:00",
                },
            ).status_code
            == 422
        )


def test_list_and_bulk_history_select_counts_are_constant(tree):
    _, db, assets, _, _, _ = tree
    checks = [check(db, assets["table"]) for _ in range(25)]
    statements = []

    def record(*args):
        if args[2].lstrip().upper().startswith("SELECT"):
            statements.append(args[2])

    event.listen(db.bind, "before_cursor_execute", record)
    try:
        page = service.list_checks(db, asset_id=assets["table"].id, limit=25)
        assert len(page.items) == 25
        assert len(statements) <= 4
        statements.clear()
        service.read_check_trends(db, [row.id for row in checks])
        assert len(statements) <= 2
    finally:
        event.remove(db.bind, "before_cursor_execute", record)
