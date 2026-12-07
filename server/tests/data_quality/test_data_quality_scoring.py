"""Verify score policy decisions without requiring a database connection."""

from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from app.data_quality.model import (
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.data_quality.scoring import calculate_asset_quality

NOW = datetime(2026, 10, 27, 12, 0)


def check(
    identifier: int,
    *,
    weight: str = "1.00",
    severity: str = "medium",
    freshness_interval_hours: int | None = None,
) -> DataQualityCheck:
    return DataQualityCheck(
        id=identifier,
        asset_id=1,
        name=f"Check {identifier}",
        weight=Decimal(weight),
        severity=severity,
        freshness_interval_hours=freshness_interval_hours,
    )


def evidence(
    identifier: int,
    outcome: str,
    *,
    execution_status: str = "completed",
    executed_at: datetime = NOW,
) -> tuple[DataQualityResult, DataQualityExecution]:
    execution = DataQualityExecution(
        id=identifier,
        execution_status=execution_status,
        started_at=executed_at,
    )
    result = DataQualityResult(
        id=identifier,
        check_id=identifier,
        execution_id=identifier,
        outcome=outcome,
        record_status="current",
        executed_at=executed_at,
    )
    return result, execution


def test_weighted_scores_use_decimal_and_round_half_up() -> None:
    checks = [check(1, weight="2.00"), check(2, weight="1.00")]
    results = {1: evidence(1, "pass"), 2: evidence(2, "warn")}

    state = calculate_asset_quality(checks, results, NOW)

    assert state.score == Decimal("83.33")
    assert state.coverage == Decimal("100.00")
    assert state.rag_status == "amber"
    assert (state.passed_checks, state.warned_checks, state.failed_checks) == (1, 1, 0)


def test_critical_failure_overrides_low_coverage_but_requires_reliable_evidence() -> (
    None
):
    checks = [
        check(1, severity="critical"),
        check(2),
        check(3),
        check(4),
    ]
    results = {1: evidence(1, "fail")}

    reliable = calculate_asset_quality(checks, results, NOW)
    unreliable_results = {
        1: evidence(1, "fail", execution_status="failed"),
    }
    unreliable = calculate_asset_quality(checks, unreliable_results, NOW)

    assert reliable.rag_status == "red"
    assert reliable.coverage == Decimal("25.00")
    assert reliable.critical_failure
    assert unreliable.rag_status == "unknown"
    assert not unreliable.critical_failure
    assert unreliable.error_checks == 1


@pytest.mark.parametrize(
    ("outcomes", "expected_score", "expected_rag"),
    [
        (["pass"], Decimal("100.00"), "green"),
        (["pass", "fail"], Decimal("50.00"), "red"),
        (
            ["pass", "pass", "fail", "missing", "missing"],
            Decimal("66.67"),
            "unknown",
        ),
        (["error"], None, "unknown"),
        ([], None, "unknown"),
    ],
)
def test_outcome_thresholds_coverage_and_no_evidence(
    outcomes: list[str], expected_score: Decimal | None, expected_rag: str
) -> None:
    checks = [check(index + 1) for index in range(len(outcomes))]
    results = {
        index + 1: evidence(index + 1, outcome)
        for index, outcome in enumerate(outcomes)
        if outcome != "missing"
    }

    state = calculate_asset_quality(checks, results, NOW)

    assert state.score == expected_score
    assert state.rag_status == expected_rag
    if "missing" in outcomes:
        assert state.missing_checks == outcomes.count("missing")


def test_stale_results_reduce_coverage_and_errors_are_not_passes() -> None:
    checks = [
        check(1, freshness_interval_hours=24),
        check(2),
    ]
    results = {
        1: evidence(1, "pass", executed_at=NOW - timedelta(hours=25)),
        2: evidence(2, "error"),
    }

    state = calculate_asset_quality(checks, results, NOW)

    assert state.score is None
    assert state.coverage == Decimal("0.00")
    assert state.rag_status == "unknown"
    assert state.error_checks == 1
    assert state.missing_checks == 1
