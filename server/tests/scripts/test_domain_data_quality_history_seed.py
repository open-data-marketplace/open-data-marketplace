"""Verify the additional demo observations cannot invent current or missing evidence."""

from datetime import datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.data_quality.model import (
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from scripts.seed_domain_data_quality_history import (
    _historical_input,
    main,
    observation_times,
)

START = datetime(2026, 1, 1)


@pytest.mark.parametrize(
    ("tier", "count", "cadence"),
    [("high", 90, 1), ("medium_high", 90, 1), ("medium", 30, 3), ("low", 13, 7)],
)
def test_history_calendar_stays_in_original_window(tier, count, cadence) -> None:
    """Maturity controls detail, not the age or duration of the original demo."""
    dates = observation_times(START, tier)
    assert len(dates) == count
    assert dates[0] == START
    assert dates[-1] <= START + timedelta(days=89)
    assert {
        later - earlier for earlier, later in zip(dates, dates[1:], strict=False)
    } == {timedelta(days=cadence)}


def test_backfill_repeats_actual_measurements_without_replacing_latest() -> None:
    """Additional results stay strictly between existing observations."""
    check = DataQualityCheck(id=1, freshness_interval_hours=24 * 21)
    earlier = DataQualityResult(
        check_id=1,
        outcome="warn",
        measured_value=Decimal("96"),
        threshold_json={"unit": "percent", "pass_at_least": 99},
        measured_value_json={"source": "synthetic"},
        executed_at=START,
    )
    latest = DataQualityResult(
        check_id=1, outcome="pass", executed_at=START + timedelta(days=14)
    )
    execution = DataQualityExecution(execution_status="completed")
    history = [(earlier, execution), (latest, execution)]
    row = _historical_input(check, history, START + timedelta(days=3))
    assert row is not None
    assert row.outcome == "warn"
    assert row.measured_value == Decimal("96")
    assert row.threshold_json == earlier.threshold_json
    assert row.measured_value_json == earlier.measured_value_json
    for day in (-1, 0, 14, 15, 90):
        assert _historical_input(check, history, START + timedelta(days=day)) is None
    assert _historical_input(check, [], START) is None


@pytest.mark.parametrize("status", ["completed", "failed", "cancelled", "running"])
def test_backfill_does_not_refresh_stale_or_interrupted_observations(status) -> None:
    """A denser calendar must not manufacture monitoring coverage in evidence gaps."""
    check = DataQualityCheck(id=1, freshness_interval_hours=24)
    execution = DataQualityExecution(execution_status=status)
    history = [
        (DataQualityResult(executed_at=START, outcome="pass"), execution),
        (
            DataQualityResult(executed_at=START + timedelta(days=14), outcome="pass"),
            execution,
        ),
    ]
    assert _historical_input(check, history, START + timedelta(days=3)) is None
    row = _historical_input(check, history, START + timedelta(hours=12))
    assert (row is not None) == (status == "completed")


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
    """The extension has the same write acknowledgement as the original seed."""
    monkeypatch.setattr("sys.argv", ["seed_domain_data_quality_history", *arguments])
    monkeypatch.setattr(
        "scripts.seed_domain_data_quality_history.application_environment",
        lambda: environment,
    )
    monkeypatch.setattr(
        "scripts.seed_domain_data_quality_history.engine",
        SimpleNamespace(url=SimpleNamespace(database="marketplace")),
    )
    with pytest.raises(SystemExit, match=message):
        main()
