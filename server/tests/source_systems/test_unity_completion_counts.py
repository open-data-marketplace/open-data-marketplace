"""Completion diagnostics cannot veto ingestion or weaken receipt-backed readiness."""

import pytest
from sqlalchemy import func, select, text

from app.source_systems.telemetry import ScanTelemetry
from app.unity_catalog.sync import comparison_units
from app.unity_catalog.sync.comparison import ComparisonMismatch
from app.unity_catalog.sync.staging_model import StagedDiscovery, StagedObservation
from app.unity_catalog.sync.staging_store import record_replay_diagnostics
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    item,
    provider,
    scan,
)
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_missing_comparison import (
    bounded_mode as bounded_mode,
)


@pytest.mark.parametrize("conflict", [False, True])
def test_diagnostic_totals_match_old_aggregate_and_readiness(world, conflict):
    # Held descendants, structural rows and duplicate claim versions are different from imported Asset counters.
    with provider(world) as remote:
        if conflict:
            remote["rows"].append(item("conflicting", "A"))
        run = scan(world)
    assert run.status == ("partially_succeeded" if conflict else "succeeded"), (
        run.error_code
    )
    db = world[0]
    db.expire_all()
    state = db.get_one(StagedDiscovery, run.id)
    summary = comparison_units.load(db, state, "completion", comparison_units.Summary)
    assert summary is not None and summary.done
    unique = db.scalar(
        select(func.count(func.distinct(StagedObservation.identity_key))).where(
            StagedObservation.run_id == run.id, StagedObservation.epoch == state.epoch
        )
    )
    # This independent original SQL is intentionally limited to isolated small fixtures.
    replay, maximum = db.execute(
        text("""SELECT count(*),coalesce(max(o.id),0)
    FROM source_staged_observation o WHERE o.run_id=:run AND o.epoch=:epoch AND NOT EXISTS(
    SELECT 1 FROM source_staged_conflict c WHERE c.run_id=o.run_id AND c.epoch=o.epoch
    AND (c.locator IS NULL OR c.locator=o.locator OR left(o.locator,length(c.locator)+1)=c.locator||'/'))"""),
        {"run": run.id, "epoch": state.epoch},
    ).one()
    assert (summary.identities, summary.replay_observations, summary.replay_max_id) == (
        unique,
        replay,
        maximum,
    )
    assert state.finalization["required_complete"] is True


def test_optional_database_timeout_preserves_session_and_missing_is_unavailable(
    world, monkeypatch
):
    # A genuine PostgreSQL cancellation inside a SAVEPOINT leaves required work committable.
    with provider(world):
        run = scan(world)
    db = world[0]
    db.expire_all()
    state = db.get_one(StagedDiscovery, run.id)
    measurement = ScanTelemetry(run.id)

    def timeout(*args):
        # This short fixture budget simulates the operational SQL timeout without a five-second test delay.
        db.execute(text("SET LOCAL statement_timeout='10ms'"))
        db.execute(text("SELECT pg_sleep(0.1)"))

    monkeypatch.setattr(comparison_units, "load", timeout)
    record_replay_diagnostics(db, state, measurement)
    assert db.scalar(text("SELECT 42")) == 42
    assert measurement.assets == {}
    assert state.comparison["replay_diagnostics"] == "unavailable_database_budget"
    db.commit()
    monkeypatch.setattr(comparison_units, "load", lambda *args: None)
    record_replay_diagnostics(db, state, measurement)
    assert state.comparison["replay_diagnostics"] == "unavailable_no_qualified_summary"


def test_corrupt_required_receipt_is_never_swallowed(world, monkeypatch):
    # Optional display totals cannot disguise a contradictory completeness receipt as a harmless telemetry failure.
    with provider(world):
        run = scan(world)
    db = world[0]
    db.expire_all()
    state = db.get_one(StagedDiscovery, run.id)

    def corrupt(*args):
        raise ComparisonMismatch()

    monkeypatch.setattr(comparison_units, "load", corrupt)
    with pytest.raises(ComparisonMismatch):
        record_replay_diagnostics(db, state, ScanTelemetry(run.id))


@pytest.mark.parametrize("failure", ["optional_timeout", "invalid_receipt"])
def test_post_application_completion_failure_contract(world, monkeypatch, failure):
    # An optional read timeout permits full finalization; a required receipt contradiction must still block readiness.
    original = comparison_units.load
    injected = False

    def completion_read(db, state, name, kind):
        nonlocal injected
        if state.phase == "application" and name == "completion" and not injected:
            injected = True
            if failure == "invalid_receipt":
                raise ComparisonMismatch()
            db.execute(text("SET LOCAL statement_timeout='10ms'"))
            db.execute(text("SELECT pg_sleep(0.1)"))
        return original(db, state, name, kind)

    monkeypatch.setattr(comparison_units, "load", completion_read)
    with provider(world):
        result = scan(world)
    assert injected and result.assets_created > 0
    db = world[0]
    db.expire_all()
    state = db.get_one(StagedDiscovery, result.id)
    if failure == "optional_timeout":
        assert result.status == "succeeded", result.error_code
        assert state.finalization["required_complete"] is True
        assert state.comparison["replay_diagnostics"] == "unavailable_database_budget"
        assert state.comparison["status"] == "verified"
    else:
        assert result.status == "failed"
        assert state.finalization.get("required_complete") is not True
