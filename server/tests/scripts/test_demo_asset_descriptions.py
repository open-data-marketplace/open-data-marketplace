"""Source-defined meanings and optional Unity Catalog comment updates remain deterministic and non-destructive."""

import json
from collections import Counter
from unittest.mock import MagicMock

import httpx2 as httpx
import pytest

from app.connectors.errors import ConnectorConnectionError, ConnectorDiscoveryError
from app.unity_catalog.connector.client import UnityCatalogRestClient
from scripts.reference_asset_descriptions import description
from scripts.seed_unity_catalog_demo import CATALOG_DESCRIPTION, CATALOG_NAME, SCHEMAS
from scripts.unity_catalog_demo_descriptions import comment_statement, update_comments
from tests.connectors.unity_catalog.test_unity_catalog_connector import using_transport


def targets():
    # Expected identities come exclusively from the checked-in hierarchy, never database-generated identifiers.
    yield (CATALOG_NAME,), CATALOG_DESCRIPTION
    for schema in SCHEMAS:
        yield (CATALOG_NAME, schema.name), schema.description
        for table in schema.tables:
            yield (
                (CATALOG_NAME, schema.name, table.name),
                description(schema.name, table.name, None, table.description),
            )
            for column in table.columns:
                yield (
                    (CATALOG_NAME, schema.name, table.name, column.name),
                    description(schema.name, table.name, column.name),
                )


def test_all_seeded_asset_meanings_have_reproducible_realistic_lengths():
    # Varied lengths exercise readable tables and full detail cards without truncating the underlying business meaning.
    first = dict(targets())
    assert first == dict(targets())
    assert len(first) == 353
    assert all(30 <= len(value) <= 800 for value in first.values())
    assert len(set(first.values())) > 300
    buckets = Counter(
        "short"
        if len(text) <= 80
        else "medium"
        if len(text) <= 200
        else "long"
        if len(text) <= 400
        else "very_long"
        for text in first.values()
    )
    assert 0.15 <= buckets["short"] / len(first) <= 0.25
    assert 0.4 <= buckets["medium"] / len(first) <= 0.6
    assert 0.20 <= buckets["long"] / len(first) <= 0.35
    assert 0.03 <= buckets["very_long"] / len(first) <= 0.08
    assert (
        "consent"
        in description(
            "silver_crm", "customer_preferences", "email_marketing_consent"
        ).lower()
    )
    assert (
        "currency"
        in description("gold_marketing", "fact_opportunity", "weighted_value").lower()
        or "pipeline"
        in description("gold_marketing", "fact_opportunity", "weighted_value").lower()
    )


def demo_client():
    # Simulate only the declared remote objects and preserve the same mutable comments across repeated metadata reads.
    client = MagicMock(spec=UnityCatalogRestClient)
    objects = {parts: {"name": parts[-1], "comment": None} for parts, _ in targets()}
    for schema in SCHEMAS:
        for table in schema.tables:
            objects[(CATALOG_NAME, schema.name, table.name)]["columns"] = [
                objects[(CATALOG_NAME, schema.name, table.name, column.name)]
                for column in table.columns
            ]
    client.list_catalogs.side_effect = lambda: iter(
        [
            objects[(CATALOG_NAME,)],
            {"name": "unrelated_catalog", "comment": "Do not change"},
        ]
    )
    client.list_schemas.side_effect = lambda catalog: iter(
        [objects[(CATALOG_NAME, schema.name)] for schema in SCHEMAS]
    )
    client.list_tables.side_effect = lambda catalog, schema, **kwargs: iter(
        [
            objects[(CATALOG_NAME, schema, table.name)]
            for definition in SCHEMAS
            if definition.name == schema
            for table in definition.tables
        ]
    )
    commands = {
        comment_statement(parts, text): (parts, text) for parts, text in targets()
    }

    def execute(warehouse, statement):
        # Only exactly scoped description operations are accepted; unrelated metadata is never part of a statement.
        parts, text = commands[statement]
        objects[parts]["comment"] = text

    client.execute_comment_statement.side_effect = execute
    return client, objects


def test_remote_updates_only_blank_comments_then_reruns_without_writes():
    # Existing source comments win over the seed, including long manually maintained business descriptions.
    client, objects = demo_client()
    manual = "Steward-maintained source meaning; preserve this exact value."
    objects[(CATALOG_NAME, "bronze_crm", "customers")]["comment"] = manual
    first = update_comments(client, "demo-warehouse")
    assert first.updated == 352 and first.preserved == 1 and first.unavailable == 0
    assert manual in first.comments.values()
    assert len(first.comments) == 353
    second = update_comments(client, "demo-warehouse")
    assert second.updated == 0 and second.preserved == 353
    assert client.execute_comment_statement.call_count == 352
    assert first.comments == second.comments


def test_remote_missing_and_failed_connections_are_reported_without_creating_objects():
    # The seed never manufactures remote tables or treats a partial write as complete synchronization.
    client, _ = demo_client()
    client.list_catalogs.return_value = iter([])
    client.list_catalogs.side_effect = None
    missing = update_comments(client, "demo-warehouse")
    assert missing.updated == 0 and missing.unavailable == 353
    client.execute_comment_statement.assert_not_called()
    client.list_catalogs.side_effect = ConnectorConnectionError()
    failed = update_comments(client, "demo-warehouse")
    assert failed.updated == 0 and failed.unavailable == 353
    assert "could not connect" in failed.message


def test_comment_sql_quotes_identifiers_and_literal_content():
    # Apostrophes and backticks in descriptions/names cannot escape the intended metadata command.
    statement = comment_statement(
        ("demo", "crm", "customer`history", "name"), "Customer's recorded name"
    )
    assert (
        statement
        == "ALTER TABLE `demo`.`crm`.`customer``history` ALTER COLUMN `name` COMMENT 'Customer\\'s recorded name'"
    )


@pytest.mark.parametrize("state", ["SUCCEEDED", "FAILED", "CANCELED", "PENDING"])
def test_supported_sql_api_uses_cancelled_timeouts_and_safe_failures(state):
    # Explicit demo writes share the connector's authenticated, no-redirect request transport.
    rest = UnityCatalogRestClient(
        "demo.databricks.example", 443, "synthetic-token", timeout_seconds=30
    )

    def respond(request):
        # Demo writes use the same protected pooled transport and are never retried.
        assert request.method == "POST"
        assert request.url.path == "/api/2.0/sql/statements"
        assert json.loads(request.content) == {
            "warehouse_id": "demo",
            "statement": "COMMENT ON CATALOG `demo` IS 'Meaning'",
            "wait_timeout": "10s",
            "on_wait_timeout": "CANCEL",
        }
        return httpx.Response(200, json={"status": {"state": state}})

    with using_transport(rest, respond):
        if state == "SUCCEEDED":
            rest.execute_comment_statement(
                "demo", "COMMENT ON CATALOG `demo` IS 'Meaning'"
            )
        else:
            with pytest.raises(ConnectorDiscoveryError):
                rest.execute_comment_statement(
                    "demo", "COMMENT ON CATALOG `demo` IS 'Meaning'"
                )
