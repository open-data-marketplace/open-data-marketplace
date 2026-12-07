"""Verify domain quality profiles against the production scoring policy."""

from datetime import datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.assets.model import Asset
from app.data_quality.model import (
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.data_quality.scoring import calculate_asset_quality
from scripts.reference_catalog import COUNTRIES
from scripts.reference_domain_data_quality import (
    DOMAIN_DQ_PROFILES,
    HISTORY_OFFSETS,
    has_evidence,
    history_outcome,
    rule_specs,
    selected_indices,
)
from scripts.seed_dap_technical_assets import (
    BASE_DOMAIN_ASSETS,
    DOMAIN_ASSETS,
    _columns_for_table,
)
from scripts.seed_domain_data_quality import _identity, _result, main, seed

NOW = datetime(2026, 10, 28, 12)


def _state(scenario: str, step: int = 9):
    """Score representative evidence with the real production policy."""
    definition = DOMAIN_ASSETS[0]
    specs = rule_specs(
        definition.tables[0].name,
        _columns_for_table(definition.tables[0], 0),
        6,
        scenario,
    )
    checks = [
        DataQualityCheck(
            id=index + 1,
            asset_id=1,
            name=spec.name,
            check_type=spec.check_type,
            severity=spec.severity,
            weight=spec.weight,
            definition=spec.definition,
            freshness_interval_hours=24,
            status="active",
        )
        for index, spec in enumerate(specs)
    ]
    results = {}
    for index, check in enumerate(checks):
        if not has_evidence(scenario, step, index, len(checks)):
            continue
        outcome = history_outcome(scenario, step, index)
        execution = DataQualityExecution(
            id=1,
            execution_status=(
                "failed"
                if scenario == "execution_error" and step == 9
                else "cancelled"
                if scenario == "cancelled" and step == 9
                else "completed"
            ),
            started_at=NOW,
            completed_at=NOW,
        )
        results[check.id] = (
            DataQualityResult(
                id=index + 1, check_id=check.id, outcome=outcome, executed_at=NOW
            ),
            execution,
        )
    return calculate_asset_quality(checks, results, now=NOW)


def test_profiles_cover_canonical_tables_and_meet_monitoring_volume_targets() -> None:
    """Preserve the established monitoring investment on the original operational demo tables."""
    assert set(DOMAIN_DQ_PROFILES) == {
        definition.domain_key for definition in BASE_DOMAIN_ASSETS
    }
    checks = monitored = 0
    coverage = {}
    for definition in BASE_DOMAIN_ASSETS:
        profile = DOMAIN_DQ_PROFILES[definition.domain_key]
        indices = selected_indices(len(definition.tables), len(profile.check_counts))
        assert len(indices) == len(set(indices)) == len(profile.scenarios)
        assert all(index < len(definition.tables) for index in indices)
        coverage[definition.domain_key] = len(indices) / len(definition.tables)
        monitored += len(indices)
        checks += sum(profile.check_counts) + 2
        for index, count, scenario in zip(
            indices, profile.check_counts, profile.scenarios, strict=True
        ):
            table = definition.tables[index]
            columns = _columns_for_table(table, index)
            specs = rule_specs(table.name, columns, count, scenario)
            assert len(specs) == count
            assert len({spec.key for spec in specs}) == count
            assert all(
                "Check 1" not in spec.name and len(spec.name) > 15 for spec in specs
            )
            assert all(spec.weight > 0 for spec in specs)
            assert all(
                any(column.name in spec.definition for column in columns)
                or spec.check_type == "freshness"
                for spec in specs
            )
    assert monitored == 67 + 6 * len(COUNTRIES)
    assert 250 <= checks - 26 * len(COUNTRIES) <= 500
    assert coverage["finance"] > 0.9 and coverage["bank"] > 0.85
    assert max(coverage[key] for key in ("hr", "it", "int")) <= 0.45
    assert (
        max(max(profile.check_counts) for profile in DOMAIN_DQ_PROFILES.values()) == 10
    )
    assert (
        len({sum(profile.check_counts) for profile in DOMAIN_DQ_PROFILES.values()}) >= 6
    )
    assert HISTORY_OFFSETS[-1] - HISTORY_OFFSETS[0] == 89


@pytest.mark.parametrize("country", [country.key for country in COUNTRIES])
def test_country_profiles_have_real_failures_and_complete_monitoring_window(
    country: str,
) -> None:
    # Issue automation requires repeated failing evidence, including in otherwise mature portfolios.
    profile = DOMAIN_DQ_PROFILES[country]
    assert sum(profile.check_counts) == 24
    assert profile.history_steps == tuple(range(10))
    assert any(
        sum(
            has_evidence(scenario, step, rule, count)
            and history_outcome(scenario, step, rule) in {"fail", "error"}
            for step in profile.history_steps
        )
        >= 2
        for scenario, count in zip(profile.scenarios, profile.check_counts, strict=True)
        for rule in range(count)
    )


def test_country_recovery_and_ingestion_gaps_use_observations_not_forced_scores() -> (
    None
):
    # Recovery and interruption stay distinct from permanently missing monitoring.
    for scenario, step in (("recovering", 0), ("remediated", 5)):
        earlier, recovered = _state(scenario, step).score, _state(scenario, 9).score
        assert earlier is not None and recovered is not None
        assert earlier < recovered
    assert has_evidence("ingestion_gaps", 7, 0, 4)
    assert history_outcome("ingestion_gaps", 7, 0) == "fail"
    assert not has_evidence("ingestion_gaps", 8, 0, 4)
    assert has_evidence("ingestion_gaps", 9, 0, 4)


@pytest.mark.parametrize(
    ("scenario", "rag"),
    [
        ("stable_high", "green"),
        ("improving", "green"),
        ("amber", "amber"),
        ("declining", "red"),
        ("poor", "red"),
        ("critical_failure", "red"),
        ("unknown", "unknown"),
        ("stale", "unknown"),
        ("execution_error", "unknown"),
        ("cancelled", "unknown"),
        ("coverage_improving", "green"),
    ],
)
def test_evidence_archetypes_produce_intended_production_states(
    scenario: str, rag: str
) -> None:
    """Do not introduce a second scoring formula to force demo colors."""
    state = _state(scenario)
    assert state.rag_status == rag
    if scenario == "critical_failure":
        assert state.critical_failure and state.failed_checks == 1
    if scenario in {"unknown", "stale", "execution_error", "cancelled"}:
        assert state.coverage < 80


def test_history_contains_improvement_deterioration_and_coverage_recovery() -> None:
    """Numeric changes emerge from changing rule evidence, not preset scores."""
    improving_start, improving_end = (
        _state("improving", 0).score,
        _state("improving", 9).score,
    )
    declining_start, declining_end = (
        _state("declining", 0).score,
        _state("declining", 9).score,
    )
    assert improving_start is not None and improving_end is not None
    assert declining_start is not None and declining_end is not None
    assert improving_start < improving_end
    assert declining_start > declining_end
    assert (
        _state("coverage_improving", 0).coverage
        < _state("coverage_improving", 9).coverage
    )
    critical_score = _state("critical_failure").score
    assert critical_score is not None and critical_score >= 95


def test_rule_identity_ignores_database_ids_and_measurement_matches_outcome() -> None:
    """Stable external identities and coherent thresholds make reruns inspectable."""
    table = DOMAIN_ASSETS[0].tables[0]
    spec = rule_specs(table.name, _columns_for_table(table, 0), 2, "stable_high")[0]
    first = Asset(
        id=1, external_qualified_name="dap_catalog://dap_customer/catalog/schema/table"
    )
    other = Asset(id=99, external_qualified_name=first.external_qualified_name)
    assert _identity(first, spec) == _identity(other, spec)
    for step, expected in ((0, Decimal(80)), (4, Decimal(96)), (9, Decimal(100))):
        result = _result(DataQualityCheck(id=1), spec, "improving", step, 0, NOW)
        assert result.measured_value == expected
        assert result.measured_value_json is None
    stale = DataQualityCheck(
        id=1, freshness_interval_hours=24, weight=Decimal(1), severity="medium"
    )
    state = calculate_asset_quality(
        [stale],
        {
            1: (
                DataQualityResult(
                    id=1, executed_at=NOW - timedelta(hours=25), outcome="pass"
                ),
                DataQualityExecution(execution_status="completed"),
            )
        },
        NOW,
    )
    assert state.missing_checks == 1 and state.rag_status == "unknown"


@pytest.mark.parametrize(
    ("environment", "arguments", "message"),
    [
        ("PRODUCTION", ["--database-name", "marketplace", "--confirm"], "cannot run"),
        ("DEVELOPMENT", ["--database-name", "other", "--confirm"], "must match"),
        ("DEVELOPMENT", ["--database-name", "marketplace"], "Re-run with --confirm"),
    ],
)
def test_cli_refuses_unsafe_or_unconfirmed_targets(
    monkeypatch, environment, arguments, message
) -> None:
    """Safety checks run before a database session or writes can begin."""
    monkeypatch.setattr("sys.argv", ["seed_domain_data_quality", *arguments])
    monkeypatch.setattr(
        "scripts.seed_domain_data_quality.application_environment", lambda: environment
    )
    monkeypatch.setattr(
        "scripts.seed_domain_data_quality.engine",
        SimpleNamespace(url=SimpleNamespace(database="marketplace")),
    )
    with pytest.raises(SystemExit, match=message):
        main()


def test_future_cutoff_is_rejected_before_database_access() -> None:
    """Demo history must never claim future observations."""
    with pytest.raises(ValueError, match="cannot be in the future"):
        seed(Mock(), reference_time=datetime.now() + timedelta(days=3))
