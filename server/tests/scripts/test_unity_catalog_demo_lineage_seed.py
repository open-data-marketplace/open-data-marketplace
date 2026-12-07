"""Validate demo dependencies independently of persistence and Databricks."""

import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy import URL

from scripts import seed_unity_catalog_demo as metadata
from scripts import seed_unity_catalog_demo_lineage as lineage
from scripts.seed_unity_catalog_demo import SCHEMAS


def _edges() -> set[tuple[str, str]]:
    """Expand multi-source definitions into the directed edges persisted by the seed."""
    return {
        (source, mapping.target)
        for mapping in lineage.MAPPINGS
        for source in mapping.sources
    }


def test_all_mappings_reference_existing_columns_and_only_adjacent_layers() -> None:
    columns = {
        f"{schema.name}.{table.name}.{column.name}"
        for schema in SCHEMAS
        for table in schema.tables
        for column in table.columns
    }
    edges = _edges()
    assert len(edges) == sum(len(mapping.sources) for mapping in lineage.MAPPINGS)
    assert {mapping.kind for mapping in lineage.MAPPINGS} == {
        "direct",
        "renamed",
        "derived",
        "aggregated",
    }
    for source, target in edges:
        assert source in columns
        assert target in columns
        assert (source.split(".")[0], target.split(".")[0]) in {
            ("bronze_crm", "silver_crm"),
            ("silver_crm", "gold_marketing"),
        }


@pytest.mark.parametrize(
    ("bronze", "silver", "gold"),
    [
        ("customers.customer_id", "customers.customer_id", "dim_customer.customer_id"),
        ("customers.first_name", "customers.full_name", "dim_customer.full_name"),
        ("customers.middle_name", "customers.full_name", "dim_customer.full_name"),
        ("customers.last_name", "customers.full_name", "dim_customer.full_name"),
        (
            "customers.preferred_language",
            "customers.preferred_language_code",
            "dim_customer.preferred_language_code",
        ),
        ("accounts.account_name", "accounts.account_name", "dim_account.account_name"),
        (
            "campaigns.campaign_name",
            "campaigns.campaign_name",
            "dim_campaign.campaign_name",
        ),
        (
            "opportunities.estimated_value",
            "opportunities.estimated_value",
            "fact_opportunity.estimated_value",
        ),
        (
            "opportunities.probability_percentage",
            "opportunities.weighted_value",
            "fact_opportunity.weighted_value",
        ),
        (
            "activities.activity_date",
            "activities.activity_timestamp",
            "fact_campaign_interaction.date_key",
        ),
        (
            "activities.activity_type",
            "activities.activity_type",
            "fact_marketing_engagement.click_count",
        ),
        (
            "leads.converted_at",
            "leads.converted_date",
            "fact_lead_conversion.days_to_conversion",
        ),
    ],
)
def test_medallion_paths_are_continuous(bronze: str, silver: str, gold: str) -> None:
    edges = _edges()
    assert (f"bronze_crm.{bronze}", f"silver_crm.{silver}") in edges
    assert (f"silver_crm.{silver}", f"gold_marketing.{gold}") in edges


def test_source_identifiers_and_consent_have_credible_inputs() -> None:
    edges = _edges()
    assert (
        "bronze_crm.customers.external_customer_id",
        "silver_crm.customers.source_customer_id",
    ) in edges
    assert {
        source
        for source, target in edges
        if target == "gold_marketing.dim_customer.marketing_consent"
    } == {
        f"silver_crm.customer_preferences.{channel}_marketing_consent"
        for channel in ("email", "sms", "phone")
    }
    assert not any(
        target.startswith("silver_crm.customer_addresses.")
        or target.startswith("gold_marketing.dim_date.")
        or target.endswith((".processed_at", ".valid_from", ".valid_to", ".is_current"))
        or target
        in {
            "silver_crm.leads.customer_id",
            "gold_marketing.fact_lead_conversion.conversion_value",
            "gold_marketing.fact_opportunity.actual_value",
            "gold_marketing.fact_opportunity.customer_key",
        }
        for _, target in edges
    )
    assert not any(
        target.endswith(
            (
                ".campaign_interaction_key",
                ".lead_conversion_key",
                ".marketing_engagement_key",
                ".opportunity_key",
            )
        )
        for _, target in edges
    )


def test_column_identity_uses_the_connector_namespace() -> None:
    assert lineage.column_qualified_name("silver_crm.customers.full_name") == (
        "unity_catalog://databricks_customer_analytics/customer_analytics/"
        "silver_crm/customers/full_name"
    )


@pytest.mark.parametrize("script", [metadata, lineage])
@pytest.mark.parametrize(
    ("configured", "acknowledged", "confirm", "message"),
    [
        (None, "marketplace", True, "match DB_NAME"),
        ("marketplace", "other", True, "match DB_NAME"),
        ("marketplace", "marketplace", False, "Re-run with --confirm"),
        ("marketplace_test", "other_test", True, "match DB_NAME"),
        ("marketplace_test", "marketplace_test", False, "Re-run with --confirm"),
    ],
)
def test_cli_requires_matching_database_and_confirmation(
    monkeypatch: pytest.MonkeyPatch,
    script: ModuleType,
    configured: str | None,
    acknowledged: str,
    confirm: bool,
    message: str,
) -> None:
    # Safety checks must happen before any database session is opened.
    monkeypatch.setattr(
        script,
        "engine",
        SimpleNamespace(url=URL.create("postgresql+psycopg", database=configured)),
    )
    monkeypatch.setattr(
        script, "SessionLocal", lambda: pytest.fail("Database must not be opened")
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["seed", "--database-name", acknowledged, *(["--confirm"] if confirm else [])],
    )
    with pytest.raises(SystemExit, match=message):
        script.main()


@pytest.mark.parametrize("script", [metadata, lineage])
@pytest.mark.parametrize(
    "database_name", ["marketplace", "catalogue", "marketplace_dev", "marketplace_test"]
)
def test_cli_seeds_explicitly_confirmed_database_without_suffix_restrictions(
    monkeypatch: pytest.MonkeyPatch, script: ModuleType, database_name: str
) -> None:
    # Both demo phases accept any acknowledged target without opening a real database.
    monkeypatch.setattr(
        script,
        "engine",
        SimpleNamespace(url=URL.create("postgresql+psycopg", database=database_name)),
    )
    session_factory = MagicMock()
    seed = MagicMock(
        return_value=SimpleNamespace(
            source_systems=1,
            assets=2,
            relationships=3,
            existing_relationships=0,
            tags=18,
            tag_assignments=176,
            descriptions_filled=353,
            descriptions_preserved=0,
            source_comment_conflicts=0,
        )
    )
    monkeypatch.setattr(script, "SessionLocal", session_factory)
    monkeypatch.setattr(script, "seed", seed)
    monkeypatch.setattr(
        sys, "argv", ["seed", "--database-name", database_name, "--confirm"]
    )

    script.main()

    seed.assert_called_once_with(session_factory.return_value.__enter__.return_value)
