from collections import Counter
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.assets.model import Asset, AssetType
from app.audit.context import current_audit_context
from app.source_systems.model import SourceSystemSyncRun
from scripts import seed_data_products as seeder
from scripts.reference_catalog import CATALOG
from scripts.reference_data_products import DISCLAIMER, PRODUCTS
from scripts.reference_use_cases import USE_CASES


def test_product_definitions_preserve_approved_counts_and_catalog_references() -> None:
    assert len(PRODUCTS) == len({p.key for p in PRODUCTS}) == 15
    assert sum(p.asset_count for p in PRODUCTS) == 47
    assert Counter(p.asset_count for p in PRODUCTS) == {4: 6, 3: 5, 2: 4}
    assert Counter(p.domain_key for p in PRODUCTS) == {
        "customer": 2,
        "finance": 2,
        "hr": 1,
        "it": 2,
        "re": 1,
        "risk": 2,
        "bank": 1,
        "life": 2,
        "nonlife": 1,
        "int": 1,
    }
    for product in PRODUCTS:
        term_names = {
            name
            for glossary in CATALOG[product.domain_key]
            for name, _ in glossary.terms
        }
        assert set(product.terms) <= term_names
        assert set(product.use_cases) <= {
            case.name for case in USE_CASES[product.domain_key]
        }
        assert product.description and product.keywords
    assert "does not represent a production-approved" in DISCLAIMER


def test_scoring_prefers_semantics_then_context_then_stable_key() -> None:
    table = AssetType(code="table", name="Table")
    keywords = seeder._keywords(PRODUCTS[0])
    assets = [
        Asset(
            id=3,
            name="unknown",
            asset_type=table,
            external_qualified_name="demo.customer.unknown",
        ),
        Asset(id=2, name="customer_profiles", asset_type=table),
        Asset(id=1, name="zz_fallback", asset_type=table),
    ]
    assert [
        a.id for a in sorted(assets, key=lambda a: seeder._rank(a, keywords, {}))
    ] == [2, 3, 1]
    assert seeder._rank(assets[2], keywords, {}) == seeder._rank(
        assets[2], keywords, {}
    )
    assert seeder._rank(assets[2], keywords, {1: "customer schema"})[1] < 0


@pytest.mark.parametrize("status", ["failed", "partially_succeeded", "cancelled"])
def test_failed_scan_never_opens_product_transaction(status: str) -> None:
    factory = MagicMock()
    factory.return_value.info = {}
    db = factory.return_value.__enter__.return_value
    source = SimpleNamespace(
        code="demo", connection=SimpleNamespace(credentials_configured=True)
    )
    db.scalars.return_value = [source]
    with (
        patch.object(seeder, "seed_default_metamodel"),
        patch.object(
            seeder,
            "enqueue_source_sync",
            return_value=SourceSystemSyncRun(id=17, source_system_id=1),
        ),
        patch.object(
            seeder,
            "run_source_system_sync",
            return_value=SimpleNamespace(status=status, error_code="test_failure"),
        ) as scan,
        patch.object(seeder, "seed_products") as seed,
        pytest.raises(RuntimeError, match="No Data Product changes"),
    ):
        seeder.run_data_product_phase("demo", factory)
    scan.assert_called_once()
    assert scan.call_args.args == (17,)
    scanner_db = scan.call_args.kwargs["session_factory"]()
    assert scanner_db is factory.return_value
    context = current_audit_context(scanner_db)
    assert context is not None
    assert context.actor_id == "source-system-scanner"
    assert context.actor_kind == "system"
    seed.assert_not_called()


@pytest.mark.parametrize("source_count", [0, 2])
def test_missing_or_ambiguous_enabled_source_does_not_scan(source_count: int) -> None:
    factory = MagicMock()
    factory.return_value.__enter__.return_value.scalars.return_value = [
        SimpleNamespace(code=str(i)) for i in range(source_count)
    ]
    with (
        patch.object(seeder, "seed_default_metamodel"),
        patch.object(seeder, "run_source_system_sync") as scan,
        pytest.raises(RuntimeError, match="Exactly one enabled demo source"),
    ):
        seeder.refresh_source(None, factory)
    scan.assert_not_called()


def test_missing_credentials_stops_before_scan() -> None:
    factory = MagicMock()
    factory.return_value.__enter__.return_value.scalars.return_value = [
        SimpleNamespace(code="demo", connection=None)
    ]
    with (
        patch.object(seeder, "seed_default_metamodel"),
        patch.object(seeder, "run_source_system_sync") as scan,
        pytest.raises(RuntimeError, match="no configured credentials"),
    ):
        seeder.refresh_source("demo", factory)
    scan.assert_not_called()


def test_refresh_is_synchronous_and_precedes_allocation() -> None:
    events: list[str] = []
    factory = MagicMock()
    with (
        patch.object(
            seeder,
            "refresh_source",
            side_effect=lambda *args: events.append("scan completed") or ("demo", 19),
        ),
        patch.object(
            seeder, "seed_products", side_effect=lambda *args: events.append("allocate")
        ),
        patch.object(
            seeder,
            "prepare_domain_assets",
            side_effect=lambda *args: events.append("domain assets"),
        ),
    ):
        seeder.run_data_product_phase("demo", factory)
    assert events == ["scan completed", "domain assets", "allocate"]


def test_reference_inventory_is_distinct_and_covers_every_product_domain() -> None:
    # Reference examples receive their own tables instead of claiming the domain Products' outputs.
    from scripts.seed_dap_technical_assets import (
        DOMAIN_ASSETS,
        _column_description_indices,
        _columns_for_table,
    )

    definitions = seeder.reference_asset_definitions()
    assert sum(len(item.tables) for item in definitions) == 47
    assert {definition.domain_key for definition in definitions} == {
        product.domain_key for product in PRODUCTS
    }
    bases = {definition.domain_key: definition for definition in DOMAIN_ASSETS}
    for definition in definitions:
        base = bases[definition.domain_key]
        assert definition.tables
        assert definition.catalog_name != base.catalog_name
        assert len(definition.tables) == sum(
            p.asset_count for p in PRODUCTS if p.domain_key == definition.domain_key
        )
        assert not {table.name for table in definition.tables} & {
            table.name for table in base.tables
        }
        # Coverage rules remain valid for smaller reference catalogues, including two-table domains.
        total_columns = sum(
            len(_columns_for_table(table, index))
            for index, table in enumerate(definition.tables)
        )
        assert _column_description_indices(definition, total_columns)


@pytest.mark.parametrize("source_domain", [None, 2])
def test_unknown_or_foreign_asset_domains_are_ineligible(
    source_domain: int | None,
) -> None:
    # Neither a domainless enterprise source nor another domain supplies this Product's outputs.
    from app.source_systems.model import SourceSystem

    source = SourceSystem(data_domain_id=source_domain, is_active=True)
    asset = Asset(source_system=source)
    assert not seeder.asset_in_domain(asset, 1)
    assert not seeder.asset_in_domain(Asset(), 1)
    source.data_domain_id = 1
    assert seeder.asset_in_domain(asset, 1)
    source.is_active = False
    assert not seeder.asset_in_domain(asset, 1)
