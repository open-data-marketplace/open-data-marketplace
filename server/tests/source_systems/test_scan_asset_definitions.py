"""Verify that scanner observations produce Asset revisions through the worker."""

import json
from http.server import BaseHTTPRequestHandler
from typing import cast
from urllib.parse import urlsplit

import pytest
from pydantic import JsonValue
from sqlalchemy import select

from app.assets.history_model import AssetHistory
from app.assets.model import Asset
from app.assets.schemas import AssetUpdate
from app.assets.service import update_asset
from app.connectors.models import DiscoveredAsset, DiscoveryBatch
from app.connectors.mysql import mapping as mysql
from app.connectors.postgresql import mapping as postgresql
from app.connectors.registry import ConnectorRegistry
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.model import SourceSystemConnection
from app.source_systems.sync_service import run_source_system_sync
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    provider,
)
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    scan as unity_scan,
)
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_sync_orchestration_mysql import FakeConnector

SOURCE_DEFINITION = "/asset/metadata_json/_source_sync/source_description"


def scan_changes(world, run_id):
    # Read the revisions by scan and stable Asset identity, independent of catalogue display names.
    return {
        asset.name: history.changed_fields_json
        for asset, history in world[0].execute(
            select(Asset, AssetHistory)
            .join(AssetHistory, AssetHistory.asset_id == Asset.id)
            .where(
                AssetHistory.scan_run_id == run_id, AssetHistory.change_source == "scan"
            )
        )
    }


def test_unity_catalog_schema_table_and_column_definitions(world):
    # Exercise the real HTTP adapter, including comments delivered by the namespace endpoints.
    with provider(world) as provider_state:
        upstream = cast(dict[str, object], provider_state)
        tables = cast(list[dict[str, object]], upstream["rows"])
        table = tables[0]
        columns = cast(list[dict[str, object]], table["columns"])
        upstream["catalogs"] = ("main",)
        upstream["rows"] = [table]
        columns[0]["type_name"] = "INT"
        first = unity_scan(world)
        assert first.status == "succeeded", first.error_code
        assert scan_changes(world, first.id) == {}

        def namespaces(handler: BaseHTTPRequestHandler) -> bool:
            # Both namespace comments are introduced after their Assets exist.
            collection = urlsplit(handler.path).path.rsplit("/", 1)[-1]
            rows = {
                "catalogs": [
                    {
                        "name": "main",
                        "id": "main-catalog",
                        "comment": "Catalog definition",
                    }
                ],
                "schemas": [
                    {
                        "name": "sales",
                        "id": "main:sales",
                        "comment": "Schema definition",
                    },
                    {"name": "moved", "id": "main:moved"},
                ],
            }.get(collection)
            if rows is None:
                return False
            handler.send_response(200)
            handler.end_headers()
            handler.wfile.write(json.dumps({collection: rows}).encode())
            return True

        upstream["respond"] = namespaces
        table["comment"] = "Table definition"
        columns[0].update(comment="Column definition", type_name="BIGINT")
        applied = unity_scan(world)
        assert applied.status == "succeeded", applied.error_code
        changes = scan_changes(world, applied.id)
        for name, kind in {
            "main": "Catalog",
            "sales": "Schema",
            "first": "Table",
            "id": "Column",
        }.items():
            assert changes.get(name, {}).get(SOURCE_DEFINITION, {}).get("new") == (
                f"{kind} definition"
            ), (name, changes)
        assert changes["id"]["/attributes/data_type"]["old"] == "INT"
        assert changes["id"]["/attributes/data_type"]["new"] == "BIGINT"


@pytest.mark.parametrize("connector_code", ["postgresql", "mysql"])
def test_database_scans_record_late_definitions_and_type_changes(world, connector_code):
    # Use the normal queue and each relational identity policy with deterministic provider observations.
    db, factory, actor, source, _ = world
    connection = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source.id
        )
    )
    source.source_type = connection.connector_type = connector_code
    connection.database_name = "finance"
    db.commit()
    pg = connector_code == "postgresql"
    kinds = (
        ("database", "schema", "table", "column")
        if pg
        else ("database", "table", "column")
    )
    names = ("finance", "ledger", "orders", "id") if pg else ("finance", "orders", "id")
    locator = postgresql.qualified_name if pg else mysql.qualified_name

    class RelationalProvider(FakeConnector):
        @property
        def connector_type(self) -> str:
            # The worker requires the provider's registered identity to match its saved connection.
            return connector_code

    def scan(description: str | None, data_type: str):
        # PostgreSQL supplies normalized comments; MySQL supplies native table/column comments in Properties.
        assets = []
        for index, (kind, name) in enumerate(zip(kinds, names, strict=True), start=1):
            native_comment = f"{description} {kind}" if description else ""
            comment: dict[str, JsonValue] = (
                {f"{kind}_comment": native_comment}
                if kind in {"table", "column"}
                else {}
            )
            assets.append(
                DiscoveredAsset(
                    asset_type_code=kind,
                    name=name,
                    external_id=postgresql.external_id("finance", kind, index)
                    if pg
                    else None,
                    external_qualified_name=locator(source.code, *names[:index]),
                    parent_external_qualified_name=locator(
                        source.code, *names[: index - 1]
                    )
                    if index > 1
                    else None,
                    attributes={"data_type": data_type, "native_type": data_type}
                    if kind == "column"
                    else {},
                    metadata_json=None if pg else comment,
                    **({"description": native_comment} if pg and description else {}),
                )
            )
        registry = ConnectorRegistry()
        registry.register(
            connector_code,
            lambda **_kwargs: RelationalProvider(
                lambda _scope: iter(
                    (DiscoveryBatch(assets=tuple(assets), is_complete=True),)
                )
            ),
            sync_policy_factory=postgresql.PostgreSQLSyncPolicy
            if pg
            else mysql.MySQLSyncPolicy,
        )
        run = enqueue_source_sync(source, db)
        db.commit()
        outcome = run_source_system_sync(
            run.id, registry=registry, session_factory=factory
        )
        db.expire_all()
        assert outcome.status == "succeeded", outcome.error_code
        return outcome

    first = scan(None, "int")
    assert scan_changes(world, first.id) == {}
    table = db.scalar(
        select(Asset).where(Asset.source_system_id == source.id, Asset.name == "orders")
    )
    assert table is not None
    update_asset(table.id, AssetUpdate(description="Curated definition"), db, actor)

    applied = scan("Added", "bigint")
    changes = scan_changes(world, applied.id)
    for kind, name in zip(kinds, names, strict=True):
        if pg or kind in {"table", "column"}:
            assert changes[name][SOURCE_DEFINITION]["old"] is None
            assert changes[name][SOURCE_DEFINITION]["new"] == f"Added {kind}"
    assert table.description == "Curated definition"
    assert "/asset/description" not in changes["orders"]
    assert changes["id"]["/attributes/data_type"]["old"] == "int"
    assert changes["id"]["/attributes/data_type"]["new"] == "bigint"

    repeat = scan("Added", "bigint")
    assert scan_changes(world, repeat.id) == {}
