"""Protect the shared-source domain boundaries and offline fixture coverage."""

from fnmatch import fnmatchcase
from types import SimpleNamespace
from typing import cast

import pytest
from sqlalchemy.orm import Session

from app.unity_catalog.connector.mapping import (
    _identity,
    column_assets,
    qualified_name,
)
from scripts.reference_logical_data_models import PHYSICAL_ENTITY_MAPPINGS
from scripts.reference_unity_domain_catalogs import (
    BANKING_CATALOGS,
    BANKING_QUARANTINE,
    DOMAIN_PREFIXES,
    SOURCE_CODE,
    rule_key,
)
from scripts.seed_dap_technical_assets import (
    DOMAIN_ASSETS,
    _external_id,
    _qualified_name,
    retained_inventory,
)
from scripts.seed_data_products import reference_asset_definitions
from scripts.seed_unity_domain_groups import FIXTURE_CATALOGS, UNMAPPED_CATALOGS


def test_every_main_and_reference_catalog_has_exactly_one_domain_inclusion() -> None:
    """Products and domain inventory share the platform without ambiguous domain admission."""
    assert len(DOMAIN_PREFIXES) == 18
    assert len({rule_key(key) for key in DOMAIN_PREFIXES}) == 18
    for definition in (*DOMAIN_ASSETS, *reference_asset_definitions()):
        matches = [
            key
            for key, prefix in DOMAIN_PREFIXES.items()
            if (
                definition.catalog_name in BANKING_CATALOGS
                if key == "bank"
                else fnmatchcase(definition.catalog_name, prefix + "_*")
            )
        ]
        assert matches == [definition.domain_key]
    assert BANKING_QUARANTINE in FIXTURE_CATALOGS
    assert BANKING_QUARANTINE not in BANKING_CATALOGS
    assert set(BANKING_CATALOGS) - {"banking_data", "banking_data_reference"} == {
        name
        for name in FIXTURE_CATALOGS
        if name.startswith("banking_") and name != BANKING_QUARANTINE
    }
    for catalog in UNMAPPED_CATALOGS:
        assert catalog in FIXTURE_CATALOGS
        assert not any(
            fnmatchcase(catalog, prefix + "_*") for prefix in DOMAIN_PREFIXES.values()
        )


def test_offline_asset_identities_match_unity_connector_fallbacks() -> None:
    """Seeded identities can later be matched by real scans without creating duplicate Assets."""
    for names in (
        ("banking_data",),
        ("banking_data", "core"),
        ("banking_data", "core", "account"),
    ):
        identity = _identity(SOURCE_CODE, names, None)
        assert _qualified_name(SOURCE_CODE, *names) == qualified_name(
            SOURCE_CODE, *names
        )
        assert (
            _external_id(identity["external_qualified_name"]) == identity["external_id"]
        )
    # The scanner scopes columns to their table token, including encoded physical names.
    for catalog, schema, table, column in (
        ("banking_data", "core", "account", "account_id"),
        ("banking space", "core schema", "account/ledger", "account/id"),
    ):
        item = next(
            column_assets(
                SOURCE_CODE,
                catalog,
                schema,
                {
                    "name": table,
                    "table_type": "MANAGED",
                    "columns": [
                        {"name": column, "type_name": "INT", "nullable": False}
                    ],
                },
                include_relationships=True,
            )
        )
        assert _external_id(item.external_qualified_name) == item.external_id


def test_logical_implementations_keep_domain_identity_on_shared_source() -> None:
    """Repeated table names and shared logical models keep their exact domain implementation context."""
    for mapping in PHYSICAL_ENTITY_MAPPINGS:
        assert mapping.source_system_code == SOURCE_CODE
        definition = next(
            item for item in DOMAIN_ASSETS if item.domain_key == mapping.domain_key
        )
        assert mapping.table_name in {table.name for table in definition.tables}
    keys = [
        (item.model_code, item.entity_code, item.domain_key, item.table_name)
        for item in PHYSICAL_ENTITY_MAPPINGS
    ]
    assert len(keys) == len(set(keys))


def test_retained_import_visibility_is_scoped_even_when_import_fails() -> None:
    """A retry can find excluded identities without changing later discovery visibility."""
    db = cast(Session, SimpleNamespace(info={}))
    with pytest.raises(RuntimeError, match="import interrupted"):
        with retained_inventory(db):
            assert db.info["include_excluded_assets"] is True
            raise RuntimeError("import interrupted")
    assert db.info["include_excluded_assets"] is False
    db.info["include_excluded_assets"] = True
    with retained_inventory(db):
        assert db.info["include_excluded_assets"] is True
    assert db.info["include_excluded_assets"] is True
