"""Bounded preloads and real provider reads retain the ordinary PostgreSQL scan contract."""

import os

import pytest
from pydantic import JsonValue, TypeAdapter
from sqlalchemy import select

from app.assets.attribute_service import build_attributes
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.model import SourceSystemConnection
from app.source_systems.sync_service import run_source_system_sync
from app.unity_catalog.connector.client import UnityCatalogRestClient
from app.unity_catalog.connector.mapping import provider_identity, qualified_name
from tests.connectors.unity_catalog.test_unity_catalog_views_mysql import configure
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    item,
    provider,
    scan,
)
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


def raw_columns(table: dict[str, object]) -> list[dict[str, JsonValue]]:
    # Invalid raw metadata fails the integration oracle rather than silently omitting source columns.
    return TypeAdapter(list[dict[str, JsonValue]]).validate_python(
        table.get("columns", [])
    )


def test_preload_overflow_falls_back_without_losing_new_or_retained_identities(
    world, monkeypatch
):
    # Tiny cache limits exercise fallback rather than allowing incomplete cached populations to imply absence.
    with provider(world) as state:
        assert scan(world).status == "succeeded"
        retained = {row.external_id: row.id for row in assets(world)}
        monkeypatch.setattr("app.assets.source_batch.MAX_ROWS", 1)
        monkeypatch.setattr("app.assets.source_batch.MAX_KEYS", 1)
        state["rows"].append(item("added", "new-provider-registration"))
        result = scan(world)
        assert result.status == "succeeded" and result.assets_created == 3
        assert result.assets_marked_missing == 0
        current = {row.external_id: row.id for row in assets(world)}
        assert all(
            current[token] == identifier for token, identifier in retained.items()
        )
        repeated = scan(world)
        assert repeated.status == "succeeded"
        assert (
            repeated.assets_created
            == repeated.assets_updated
            == repeated.assets_marked_missing
            == 0
        )


def test_bounded_live_unity_scan_uses_isolated_marketplace_persistence(
    world, record_property
):
    # Explicit opt-in identifies a real local provider while all Marketplace writes remain fixture-owned.
    catalog = os.getenv("UNITY_SCAN_LIVE_CATALOG")
    schema = os.getenv("UNITY_SCAN_LIVE_SCHEMA")
    if not catalog or not schema:
        pytest.skip(
            "Set UNITY_SCAN_LIVE_CATALOG and UNITY_SCAN_LIVE_SCHEMA for an authorized bounded localhost:8081 read"
        )
    client = UnityCatalogRestClient(
        "localhost",
        8081,
        "",
        timeout_seconds=10,
        protocol="http",
        authentication="none",
    )
    try:
        expected = list(
            client.list_tables(catalog, schema, include_columns=True, max_results=50)
        )
    finally:
        client.close()
    expected_count = 2 + len(expected) + sum(len(raw_columns(row)) for row in expected)
    assert 2 < expected_count <= 200, (
        "Select a small existing schema; never run an unbounded integration scan"
    )
    configure(world)
    db, factory, _, source, _ = world
    connection = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source.id
        )
    )
    assert connection is not None
    connection.host, connection.port = "localhost", 8081
    source.import_lineage = False
    queued = enqueue_source_sync(source, db)
    queued.scope_json = {"requested": {"catalogs": [catalog], "schemas": [schema]}}
    db.commit()
    result = run_source_system_sync(queued.id, session_factory=factory)
    db.expire_all()
    assert result.status == "succeeded", (result.error_code, result.error_message)
    assert result.assets_discovered == result.assets_created == expected_count
    assert result.assets_marked_missing == 0
    imported = {row.external_qualified_name: row for row in assets(world)}
    expected_names = {
        qualified_name(source.code, catalog),
        qualified_name(source.code, catalog, schema),
    }
    for table in expected:
        # Provider registration identity and column facts are compared with independent raw REST metadata.
        name = table["name"]
        native = table["table_id"]
        assert isinstance(name, str) and isinstance(native, str)
        locator = qualified_name(source.code, catalog, schema, name)
        expected_names.add(locator)
        assert imported[locator].external_id == provider_identity("object", native)
        for column in raw_columns(table):
            column_name = column["name"]
            assert isinstance(column_name, str)
            column_locator = qualified_name(
                source.code, catalog, schema, name, column_name
            )
            expected_names.add(column_locator)
            values = {
                value.attribute_type.code: value.value
                for value in build_attributes(imported[column_locator], db).items
            }
            for source_key, attribute in [
                ("type_name", "data_type"),
                ("type_text", "native_type"),
                ("nullable", "nullable"),
                ("type_precision", "precision"),
                ("type_scale", "scale"),
            ]:
                if source_key in column:
                    assert values.get(attribute) == column[source_key]
    assert set(imported) == expected_names
    edges = list(
        db.scalars(
            select(AssetRelationship)
            .join(AssetRelationshipType)
            .join(Asset, Asset.id == AssetRelationship.source_asset_id)
            .where(
                Asset.source_system_id == source.id,
                AssetRelationshipType.code == "contains",
            )
        )
    )
    assert len(edges) == expected_count - 1
    record_property(
        "live_provider",
        f"http://localhost:8081/api/2.1/unity-catalog; catalog={catalog}; schema={schema}; assets={expected_count}",
    )
