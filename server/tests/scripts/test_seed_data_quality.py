"""Verify deterministic Data Quality demo profiles and measurements."""

from datetime import date, datetime
from decimal import Decimal

import pytest

from app.assets.model import Asset
from app.data_quality.model import DataQualityCheck
from app.source_systems.model import SourceSystem
from scripts.seed_data_quality import (
    PERCENT_THRESHOLDS,
    CheckSpec,
    _check_specs,
    _demo_execution_id,
    _execution_payload,
    _measurement,
    _quality_outcome,
    _scenario_for,
)

RUN_AT = datetime(2026, 10, 27, 6, 0)


def spec(
    dimension: str = "completeness",
) -> CheckSpec:
    return CheckSpec(
        key="completeness:reference_id",
        name="Reference ID completeness",
        dimension=dimension,
        column_name="reference_id",
        definition="At least 99% of reference IDs are present.",
        severity="high",
        weight=Decimal("1.50"),
        freshness_interval_hours=72,
    )


def test_scenario_profiles_are_repeatable_and_use_known_table_context() -> None:
    assert (
        _scenario_for(
            Asset(
                name="customers",
                external_qualified_name="catalog/bronze_crm/customers",
            )
        )
        == "degrading"
    )
    assert (
        _scenario_for(
            Asset(
                name="calendar",
                external_qualified_name="warehouse/reference/calendar",
            )
        )
        == "healthy"
    )


def test_checks_target_discovered_columns_and_preserve_missing_coverage() -> None:
    customers = Asset(
        name="customers",
        display_name="Customers",
        external_qualified_name="catalog/bronze_crm/customers",
    )
    specs = _check_specs(
        customers,
        ["Customer_ID", "email_address"],
        product_linked=True,
    )
    missing_coverage = _check_specs(
        Asset(
            name="campaigns",
            external_qualified_name="catalog/bronze_crm/campaigns",
        ),
        [],
        product_linked=False,
    )

    assert specs[0].column_name == "Customer_ID"
    assert specs[0].key == "completeness:customer_id"
    assert specs[0].freshness_interval_hours == 72
    assert any(item.column_name == "email_address" for item in specs)
    assert missing_coverage[0].never_execute


@pytest.mark.parametrize(
    ("outcome", "expected_comparison"),
    [
        ("pass", "pass"),
        ("warn", "warn"),
        ("fail", "fail"),
    ],
)
def test_scenario_measurements_match_their_threshold_ranges(
    outcome: str, expected_comparison: str
) -> None:
    check_spec = spec()
    value = _measurement(outcome, check_spec)
    assert value is not None
    pass_threshold = PERCENT_THRESHOLDS[check_spec.dimension]
    warn_threshold = pass_threshold - Decimal("5.00")
    comparison = (
        "pass"
        if value >= pass_threshold
        else "warn"
        if value >= warn_threshold
        else "fail"
    )

    assert comparison == expected_comparison


def test_execution_payloads_are_deterministic_and_keep_failure_evidence() -> None:
    asset = Asset(
        id=19,
        name="Reference calendar",
        external_qualified_name="warehouse/reference/calendar",
        source_system=SourceSystem(code="warehouse"),
    )
    check = DataQualityCheck(
        id=73,
        external_check_id="stable-reference-check",
    )
    checks_by_asset = {asset.id: [(check, spec())]}

    payload = _execution_payload(
        "warehouse",
        date(2026, 10, 27),
        RUN_AT,
        0,
        checks_by_asset,
        [asset],
        {asset.id},
        RUN_AT,
    )
    failed_payload = _execution_payload(
        "warehouse",
        date(2026, 12, 3),
        RUN_AT,
        37,
        checks_by_asset,
        [asset],
        {asset.id},
        RUN_AT,
    )

    assert payload is not None
    assert payload.external_execution_id == "dq-demo-v1:warehouse:20261027"
    assert payload.results[0].outcome == "pass"
    assert payload.results[0].measured_value == Decimal("99.20")
    assert payload.results[0].threshold_json == {
        "pass_at_least": 99.0,
        "warn_at_least": 94.0,
        "unit": "percent",
    }
    assert failed_payload is not None
    assert failed_payload.execution_status == "failed"
    assert failed_payload.results[0].outcome == "error"
    assert failed_payload.results[0].measured_value is None


def test_execution_identity_uses_source_and_calendar_day() -> None:
    assert _demo_execution_id("warehouse", date(2026, 10, 27)) == (
        "dq-demo-v1:warehouse:20261027"
    )
    assert _quality_outcome("degrading", 25) == "warn"
    assert _quality_outcome("incident_recovery", 30) == "fail"
