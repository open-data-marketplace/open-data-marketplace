"""Verify score explanations match direct inventory quality on real MySQL."""

from datetime import datetime
from decimal import Decimal

import pytest
from sqlalchemy import event, select

from app.core.database.session import engine
from app.data_quality import hierarchy, scoring, service
from app.data_quality.model import DataQualityExecution, DataQualityResult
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
    monkeypatch.setattr(scoring, "datetime", FixedDateTime)


def test_current_direct_evidence_priority_measurements_and_bounded_queries(tree):
    _, db, assets, _, _, _ = tree
    table = assets["table"]
    checks = [
        check(db, table, "pass"),
        check(db, table, "fail", weight="3"),
        check(db, table, "warn"),
        check(db, table, "pass", run_status="failed"),
        check(db, table, "pass", age=25),
        check(db, table, None),
        check(db, table, "fail"),
        check(db, table, "fail", status="inactive"),
    ]
    for index, row in enumerate(checks):
        row.name = f"Check {index}"
    result = db.scalar(
        select(DataQualityResult).where(DataQualityResult.check_id == checks[1].id)
    )
    assert result is not None
    result.measured_value = Decimal("91.2")
    result.measured_value_json = {"unit": "percent"}
    result.threshold_json = {"minimum": 95}
    result.message = "Below the provider's required completeness"
    # A separate historical execution avoids the existing ingestion uniqueness key.
    run = DataQualityExecution(execution_status="completed", started_at=NOW)
    db.add(run)
    db.flush()
    db.add(
        DataQualityResult(
            check_id=checks[1].id,
            execution_id=run.id,
            outcome="pass",
            record_status="archived",
            executed_at=NOW,
        )
    )
    db.flush()
    statements = []

    def record(*args):
        if args[2].lstrip().upper().startswith("SELECT"):
            statements.append(args[2])

    event.listen(db.bind, "before_cursor_execute", record)
    try:
        details = service.read_score_details(db, table.id)
    finally:
        event.remove(db.bind, "before_cursor_execute", record)
    assert len(statements) <= 3
    assert details.scope == "direct" and details.total_checks == 7
    assert [row.outcome for row in details.checks] == [
        "fail",
        "fail",
        "warn",
        "error",
        "pass",
    ]
    assert [row.id for row in details.checks[:2]] == [checks[1].id, checks[6].id]
    assert details.failed_checks == 2 and details.warned_checks == 1
    assert details.passed_checks == 1 and details.error_checks == 1
    assert details.missing_checks == 2
    evidence = details.checks[0].result
    assert evidence is not None and evidence.record_status == "current"
    assert evidence.measured_value == Decimal("91.2")
    assert evidence.measured_value_json == {"unit": "percent"}
    assert evidence.threshold_json == {"minimum": 95}
    remaining = service.read_score_details(db, table.id, offset=5)
    assert [row.outcome for row in remaining.checks] == [
        "not_evaluated",
        "not_evaluated",
    ]
    assert remaining.checks[0].result is not None
    assert remaining.checks[1].result is None


def test_api_scope_counts_unknown_and_current_inventory_consistency(tree):
    client, db, assets, _, _, _ = tree
    check(db, assets["table"], "warn", weight="2")
    check(db, assets["column"], "pass", weight="3")
    direct = service.read_score_details(db, assets["table"].id)
    aggregate = hierarchy.read_asset_aggregate(db, assets["table"].id, now=NOW)
    assert direct.score == Decimal("50") and aggregate.score == Decimal("80")
    for prefix in ("/api", "/api/public"):
        response = client.get(
            f"{prefix}/data-quality/assets/{assets['table'].id}/score-details"
        )
        assert response.status_code == 200
        data = response.json()
        assert data["scope"] == "direct" and data["score"] == "50.00"
        assert len(data["checks"]) == 1
        assert data["asset"]["name"] == assets["table"].name
        assert response.headers["cache-control"] == "no-store"
        for params in ({"offset": -1}, {"limit": 0}, {"limit": 6}):
            assert client.get(response.url, params=params).status_code == 422
        assert (
            client.get(
                f"{prefix}/data-quality/assets/2147483647/score-details"
            ).status_code
            == 404
        )
    assessment = service.read_current_assessment(db, assets["table"].id)
    assert assessment is not None
    assert (
        direct.score == assessment.score and direct.rag_status == assessment.rag_status
    )
    assert direct.coverage == assessment.coverage
    response = client.get(
        "/api/public/data-quality/overview",
        params={"search": assets["table"].name, "limit": 100},
    )
    assert response.status_code == 200
    inventory = next(
        row
        for row in response.json()["items"]
        if row["asset"]["id"] == assets["table"].id
    )
    for field in (
        "score",
        "rag_status",
        "coverage",
        "passed_checks",
        "warned_checks",
        "failed_checks",
        "error_checks",
    ):
        assert inventory[field] == direct.model_dump(mode="json")[field]
    empty = service.read_score_details(db, assets["empty"].id)
    assert empty.score is None and empty.rag_status == "unknown" and empty.checks == []
    check(db, assets["empty"], None)
    missing = service.read_score_details(db, assets["empty"].id)
    assert missing.score is None and missing.total_checks == missing.missing_checks == 1
    assert missing.checks[0].outcome == "not_evaluated"
