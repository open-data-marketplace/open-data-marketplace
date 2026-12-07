"""Verify equal-weighted Product quality projections without a database."""

from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.assets.model import Asset, AssetType
from app.data_quality import service
from app.data_quality.model import DataQualityAssessment
from app.data_quality.scoring import QualityState
from app.data_quality.service import _product_assessment_projection
from app.domains.model import Domain

ASSESSED_AT = datetime(2026, 10, 27, 12, 0)


def asset(identifier: int) -> Asset:
    return Asset(
        id=identifier,
        asset_type_id=1,
        name=f"asset-{identifier}",
        asset_type=AssetType(id=1, name="Table"),
    )


def assessment(
    identifier: int,
    *,
    score: str | None,
    coverage: str,
    rag_status: str,
    passed: int = 0,
    warned: int = 0,
    failed: int = 0,
    errors: int = 0,
    missing: int = 0,
) -> DataQualityAssessment:
    return DataQualityAssessment(
        id=identifier,
        asset_id=identifier,
        score=Decimal(score) if score is not None else None,
        coverage=Decimal(coverage),
        rag_status=rag_status,
        total_checks=passed + warned + failed + errors + missing,
        passed_checks=passed,
        warned_checks=warned,
        failed_checks=failed,
        error_checks=errors,
        missing_checks=missing,
        record_status="current",
        policy_version="1",
        assessed_at=ASSESSED_AT,
    )


def state(
    *,
    critical_failure: bool = False,
    latest_execution_at: datetime | None = None,
) -> QualityState:
    return QualityState(
        score=None,
        coverage=Decimal("100"),
        rag_status="unknown",
        total_checks=0,
        passed_checks=0,
        warned_checks=0,
        failed_checks=0,
        error_checks=0,
        missing_checks=0,
        latest_execution_at=latest_execution_at,
        critical_failure=critical_failure,
        evidence_hash="",
    )


def test_product_score_is_equal_weighted_and_partial_coverage_is_explicit() -> None:
    assets = [asset(1), asset(2), asset(3), asset(1)]
    assessments = {
        1: assessment(1, score="96", coverage="100", rag_status="green", passed=1),
        2: assessment(2, score="80", coverage="100", rag_status="amber", warned=1),
    }

    result = _product_assessment_projection(
        30, assets, assessments, {identifier: state() for identifier in (1, 2, 3)}
    )

    assert result.score == Decimal("88.00")
    assert result.rag_status == "unknown"
    assert result.coverage == Decimal("66.67")
    assert result.asset_coverage == Decimal("66.67")
    assert result.total_assets == 3
    assert result.assets_with_valid_assessments == 2
    assert result.assets_without_assessments == 1
    assert result.assets_with_unknown_assessments == 0
    assert (result.total_checks, result.passed_checks, result.warned_checks) == (
        2,
        1,
        1,
    )
    assert [row.asset.id for row in result.assets] == [1, 2, 3]
    assert len(result.contributing_assets) == 2
    assert [asset.id for asset in result.unknown_assets] == [3]


def test_full_coverage_uses_existing_rag_thresholds_and_excludes_unknown_scores() -> (
    None
):
    assets = [asset(1), asset(2), asset(3)]
    assessments = {
        1: assessment(1, score="96", coverage="100", rag_status="green"),
        2: assessment(2, score="80", coverage="100", rag_status="amber"),
        3: assessment(3, score="99", coverage="79", rag_status="unknown"),
    }

    result = _product_assessment_projection(
        30, assets, assessments, {identifier: state() for identifier in (1, 2, 3)}
    )

    assert result.score == Decimal("88.00")
    assert result.coverage == Decimal("93.00")
    assert result.asset_coverage == Decimal("66.67")
    assert result.rag_status == "amber"
    assert result.assets_with_unknown_assessments == 1
    assert result.assets[2].score == Decimal("99")
    assert result.assets[2].rag_status == "unknown"
    assert len(result.contributing_assets) == 2


def test_critical_failure_overrides_product_coverage_and_unknown_assessments() -> None:
    result = _product_assessment_projection(
        30,
        [asset(1), asset(2)],
        {1: assessment(1, score="100", coverage="100", rag_status="green")},
        {1: state(), 2: state(critical_failure=True)},
    )

    assert result.rag_status == "red"
    assert result.score == Decimal("100")
    # A critical failure in an unscored Asset still makes the high-scoring Product actionable.
    assert service.matches_low_quality_product(result, maximum_score=Decimal("80"))


def test_empty_product_returns_unknown_without_a_fake_score() -> None:
    result = _product_assessment_projection(30, [], {}, {})

    assert result.score is None
    assert result.rag_status == "unknown"
    assert result.coverage == Decimal("0.00")
    assert result.asset_coverage == Decimal("0.00")
    assert result.total_assets == 0


def test_read_only_product_assessments_do_not_recalculate(monkeypatch) -> None:
    """Governance insight reads reuse projections without writing refreshed assessments."""
    session = MagicMock()
    session.execute.return_value = []
    refresh = MagicMock()
    monkeypatch.setattr(service, "recalculate_asset_assessments", refresh)
    monkeypatch.setattr(service, "load_asset_qualities", lambda *_args: {})

    result = service.read_product_assessments(session, [30], recalculate=False)

    assert result[30].score is None
    refresh.assert_not_called()


def test_domain_quality_overview_reuses_asset_rollup_and_counts_before_filter(
    monkeypatch,
) -> None:
    risk = Domain(id=10, name="Risk", description="Risk data", icon="shield")
    finance = Domain(
        id=11, name="Finance", description="Finance data", icon="chart-pie"
    )

    class Rows:
        def __init__(self, rows):
            self.rows = rows

        def __iter__(self):
            return iter(self.rows)

    session = MagicMock()
    session.scalars.return_value = Rows([risk, finance])
    session.execute.return_value = Rows(
        [
            # Mirror the stable governance key returned by the MySQL rollup.
            SimpleNamespace(
                quality_domain_id=10,
                total_assets=2,
                monitored_assets=2,
                assessed_assets=2,
                score=Decimal("88"),
                coverage=Decimal("100"),
                critical_failure=0,
                assessed_at=ASSESSED_AT,
                total_checks=2,
                passed_checks=1,
                warned_checks=1,
                failed_checks=0,
                error_checks=0,
                missing_checks=0,
            ),
        ]
    )

    result = service.read_domain_quality_overview(
        session,
        rag_status="amber",
        sort_by="score",
        sort_direction="desc",
    )

    assert result.total == 1
    assert result.items[0].domain_name == "Risk"
    assert result.items[0].score == Decimal("88.00")
    assert result.items[0].rag_status == "amber"
    assert result.items[0].total_assets == 2
    assert result.items[0].monitored_assets == 2
    assert result.items[0].assessed_assets == 2
    assert result.items[0].total_active_checks == 2
    assert result.summary.total_domains == 2
    assert result.summary.amber_domains == 1
    assert result.summary.unknown_domains == 1

    sorted_result = service.read_domain_quality_overview(
        session,
        sort_by="score",
        sort_direction="desc",
    )
    assert [item.domain_name for item in sorted_result.items] == ["Risk", "Finance"]
    assert sorted_result.items[1].score is None
    session.commit.assert_not_called()
    session.flush.assert_not_called()
