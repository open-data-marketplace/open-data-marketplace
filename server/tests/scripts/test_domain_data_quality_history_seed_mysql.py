"""Prove the history extension is additive against the real MySQL seed chain."""

from collections import defaultdict
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.data_quality import service
from app.data_quality.model import (
    DataQualityAssessment,
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.data_quality.schemas import DataQualityExecutionCreate, DataQualityResultInput
from app.data_quality.scoring import (
    calculate_asset_quality,
    load_asset_qualities,
    recalculate_asset_assessments,
)
from scripts.seed_application_domains_and_daps import seed as seed_daps
from scripts.seed_dap_technical_assets import seed as seed_assets
from scripts.seed_domain_data_products import seed as seed_products
from scripts.seed_domain_data_quality import INSTANCE, _plan
from scripts.seed_domain_data_quality import seed as seed_quality
from scripts.seed_domain_data_quality_history import HISTORY_PREFIX, seed
from tests.scripts.seed_support import seed_policy_administrator
from tests.scripts.test_domain_data_quality_seed_mysql import _domain_owners
from tests.scripts.test_domain_data_quality_seed_mysql import db as db  # noqa: F401
from tests.scripts.test_domain_data_quality_seed_mysql import pytestmark as pytestmark


def _stored(db: Session) -> dict[str, dict[int, tuple[object, ...]]]:
    """Freeze persisted values, including unrelated records and audit timestamps."""
    return {
        model.__tablename__: {
            row.id: tuple(row) for row in db.execute(select(model.__table__))
        }
        for model in (
            DataQualityCheck,
            DataQualityExecution,
            DataQualityResult,
            DataQualityAssessment,
        )
    }


def test_history_extension_preserves_existing_rows_and_adds_dense_trends(
    db: Session,
) -> None:
    """Test full preservation, as-of scoring, history APIs and both seed reruns."""
    _domain_owners(db)
    seed_policy_administrator(db)
    seed_daps(db)
    seed_assets(db)
    seed_products(db)

    with pytest.raises(RuntimeError, match="original domain Data Quality seed"):
        seed(db)
    now = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=1)
    seed_quality(db, reference_time=now)
    plans, _ = _plan(db)
    asset_ids = [plan.asset.id for plan in plans]
    unrelated = Asset(
        name="Unrelated historical evidence",
        asset_type_id=plans[0].asset.asset_type_id,
    )
    db.add(unrelated)
    db.flush()
    external_check = DataQualityCheck(
        asset_id=unrelated.id, name="Independent check", provider="external"
    )
    db.add(external_check)
    db.flush()
    service.create_seed_execution(
        db,
        DataQualityExecutionCreate(
            provider="external",
            external_execution_id="unrelated-history-fixture",
            started_at=now,
            results=[
                DataQualityResultInput(check_id=external_check.id, outcome="pass")
            ],
        ),
    )
    recalculate_asset_assessments(db, [unrelated.id], commit=False, now=now)
    original_states = load_asset_qualities(db, asset_ids, now)
    before = _stored(db)
    sample = next(plan for plan in plans if plan.scenario == "improving")
    trend_before = service.read_quality_trend(db, asset_id=sample.asset.id, days=90)
    points_before = sum(
        point.average_score is not None for point in trend_before.points
    )
    assessments_before = service.list_assessment_history(db, sample.asset.id).total
    db.commit()
    report = seed(db)
    created = report["created"]
    assert isinstance(created, dict)
    assert created["checks"] == 0
    assert created["executions"] > 2500
    assert created["results"] > 15000
    assert created["assessments"] > 2500
    after = _stored(db)
    for table, rows in before.items():
        assert all(after[table][key] == value for key, value in rows.items())
    assert load_asset_qualities(db, asset_ids, now) == original_states
    # Every historical score must use only the last evidence available at its date.
    checks = list(
        db.scalars(
            select(DataQualityCheck).where(
                DataQualityCheck.external_instance == INSTANCE
            )
        )
    )
    evidence = list(
        db.execute(
            select(DataQualityResult, DataQualityExecution)
            .join(DataQualityExecution)
            .where(DataQualityResult.check_id.in_([check.id for check in checks]))
        )
    )
    histories = defaultdict(list)
    for result, execution in evidence:
        histories[result.check_id].append((result, execution))
        if (execution.external_execution_id or "").startswith(HISTORY_PREFIX):
            assert result.record_status == "archived"
    snapshots = list(
        db.scalars(
            select(DataQualityAssessment).where(
                DataQualityAssessment.asset_id.in_(asset_ids)
            )
        )
    )
    for snapshot in snapshots:
        active = [
            check
            for check in checks
            if check.asset_id == snapshot.asset_id and check.status == "active"
        ]
        as_of = {}
        for check in active:
            eligible = [
                pair
                for pair in histories[check.id]
                if pair[0].executed_at <= snapshot.assessed_at
            ]
            if eligible:
                as_of[check.id] = max(
                    eligible,
                    key=lambda pair: (pair[0].executed_at, pair[0].execution_id),
                )
        state = calculate_asset_quality(active, as_of, snapshot.assessed_at)
        assert (
            snapshot.score,
            snapshot.coverage,
            snapshot.rag_status,
            snapshot.passed_checks,
            snapshot.warned_checks,
            snapshot.failed_checks,
            snapshot.error_checks,
            snapshot.missing_checks,
        ) == (
            state.score,
            state.coverage,
            state.rag_status,
            state.passed_checks,
            state.warned_checks,
            state.failed_checks,
            state.error_checks,
            state.missing_checks,
        )
        if snapshot.id not in before["data_quality_assessment"]:
            assert snapshot.record_status == "archived"
            assert snapshot.evidence_hash == state.evidence_hash
    trend_after = service.read_quality_trend(db, asset_id=sample.asset.id, days=90)
    assert (
        sum(point.average_score is not None for point in trend_after.points)
        >= points_before
    )
    assessments_after = service.list_assessment_history(db, sample.asset.id).total
    assert assessments_after > assessments_before
    # Cadences retain stale gaps: HR's original 42/35-day gaps are not filled past 21 days.
    for domain, expected in (("finance", 90), ("customer", 30), ("hr", 11)):
        plan = next(
            plan
            for plan in plans
            if plan.domain_key == domain
            and plan.scenario in {"stable_high", "improving", "poor"}
        )
        check = next(check for check in checks if check.asset_id == plan.asset.id)
        _, total = service.list_check_results(db, check.id, limit=100)
        assert total == expected
        trends = service.read_check_trends(db, [check.id], days=90)
        assert len(trends.items) == 1
        # The test ends yesterday, so the rolling window omits its first UTC date.
        assert len(trends.items[0].points) == expected - 1
    db.commit()
    assert set(seed(db)["created"].values()) == {0}
    assert _stored(db) == after
    db.commit()
    assert set(seed_quality(db, reference_time=now)["created"].values()) == {0}
    assert _stored(db) == after
    db.commit()
    # A manually curated rule blocks the extension without undoing that curation.
    checks[0].name = "Curated check to preserve"
    db.commit()
    curated = _stored(db)
    db.commit()
    with pytest.raises(RuntimeError, match="was curated"):
        seed(db)
    assert _stored(db) == curated
