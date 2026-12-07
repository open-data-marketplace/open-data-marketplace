"""Verify the DAP technical Asset plan without database access."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.assets.model import AssetRelationshipType, AssetType
from app.connectors.models import DiscoveredAsset
from app.source_systems.model import SourceSystem
from scripts.seed_dap_technical_assets import (
    DAP_DEFINITIONS,
    DOMAIN_ASSETS,
    SEED_DESCRIPTION_KEY,
    SEED_METADATA_KEY,
    SEED_OWNER_KEY,
    SEED_VERSION,
    UNSET,
    _column_description_indices,
    _columns_for_table,
    _logical_type,
    _persist_discovered_asset,
    _validate_specifications,
)


def _column_count(definition) -> int:
    return sum(
        len(_columns_for_table(table, index))
        for index, table in enumerate(definition.tables)
    )


def test_technical_definitions_cover_ten_daps_with_operational_subjects() -> None:
    """Keep generated technical metadata aligned with the canonical DAP catalogue."""
    _validate_specifications()
    assert len(DOMAIN_ASSETS) == len(DAP_DEFINITIONS) == 18
    assert {item.domain_key for item in DOMAIN_ASSETS} == {
        item.domain_key for item in DAP_DEFINITIONS
    }
    assert sum(len(item.tables) for item in DOMAIN_ASSETS) == 185
    assert sum(_column_count(item) for item in DOMAIN_ASSETS) == 1560
    assert all(8 <= len(item.tables) <= 13 for item in DOMAIN_ASSETS)
    for definition in DOMAIN_ASSETS:
        assert len({table.name for table in definition.tables}) == len(
            definition.tables
        )


def test_maturity_profiles_have_repeatable_coverage_and_real_documentation_gaps() -> (
    None
):
    """Maturity varies by domain and leaves the first table intentionally sparse."""
    coverage = {}
    for definition in DOMAIN_ASSETS:
        total_columns = _column_count(definition)
        described_columns = _column_description_indices(definition, total_columns)
        first_table_size = len(_columns_for_table(definition.tables[0], 0))
        coverage[definition.domain_key] = (
            len(definition.table_description_indices) / len(definition.tables),
            len(definition.table_owner_indices) / len(definition.tables),
            len(described_columns) / total_columns,
        )
        assert described_columns == _column_description_indices(
            definition, total_columns
        )
        assert described_columns & set(range(first_table_size)) == {0}
        assert 0 < len(definition.table_description_indices) <= len(definition.tables)
        assert 0 < len(definition.table_owner_indices) < len(definition.tables)
        assert len(described_columns) < total_columns

    assert len(set(coverage.values())) > 1
    assert coverage["finance"][0] > coverage["hr"][0]
    assert coverage["bank"][1] > coverage["int"][1]


def test_sql_types_map_to_existing_column_attributes() -> None:
    """Use only the typed values supported by the production column metamodel."""
    assert _logical_type("DECIMAL(14,4)") == ("decimal", 14, 4)
    assert _logical_type("VARCHAR(120)") == ("string", None, None)
    assert _logical_type("TIMESTAMP") == ("datetime", None, None)
    with pytest.raises(RuntimeError, match="Unsupported demo SQL type"):
        _logical_type("GEOGRAPHY")


def test_persist_keeps_manual_description_and_owner_changes_as_rerun_baselines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep intentional owner and description edits across every subsequent rerun."""
    existing = SimpleNamespace(
        metadata_json={
            SEED_METADATA_KEY: SEED_VERSION,
            SEED_DESCRIPTION_KEY: "Seed description.",
            SEED_OWNER_KEY: 42,
        },
        description="Manual description.",
        data_owner_id=None,
        data_owner_since=None,
    )
    asset = DiscoveredAsset(
        asset_type_code="table",
        external_id="stable-id",
        external_qualified_name="dap_catalog://dap_test/catalog/table",
        name="table",
        description="Seed description.",
    )
    monkeypatch.setattr(
        "scripts.seed_dap_technical_assets.find_asset_by_source_identity",
        lambda *args, **kwargs: existing,
    )
    upsert = Mock(asset=existing, created=False)
    persist_source = Mock(return_value=upsert)
    monkeypatch.setattr(
        "scripts.seed_dap_technical_assets.upsert_asset_from_source", persist_source
    )

    persisted, created, relationship_created = _persist_discovered_asset(
        Mock(),
        SourceSystem(id=7, code="dap_test", name="Test DAP", source_type="mysql"),
        {"table": AssetType(code="table", name="Table")},
        asset,
        {},
        AssetRelationshipType(code="contains", name="Contains", is_active=True),
        desired_owner_id=42,
    )

    assert persisted is existing
    assert not created and not relationship_created
    assert existing.description == "Manual description."
    assert existing.data_owner_id is None
    assert persist_source.call_args.kwargs["description"] is UNSET
    assert (
        persist_source.call_args.kwargs["metadata_json"][SEED_DESCRIPTION_KEY]
        == "Seed description."
    )
    assert persist_source.call_args.kwargs["metadata_json"][SEED_OWNER_KEY] == 42
