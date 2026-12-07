"""Offline managed-fixture safety before any hosted mutation canary."""

import copy
import unittest

from databricks_fixtures import DatabricksFixtureClient


def payload():
    # A small decimal table exercises the known REST representation difference without changing its logical type.
    return {
        "name": "records",
        "catalog_name": "owned",
        "schema_name": "fixture",
        "table_type": "EXTERNAL",
        "data_source_format": "CSV",
        "storage_location": "file:/tmp/owned.csv",
        "comment": "Synthetic fixture",
        "properties": {"demo.seed": "simulation", "demo.csv.header": "true"},
        "columns": [
            {
                "name": "amount",
                "type_name": "DECIMAL",
                "type_text": "decimal(18,2)",
                "type_precision": 18,
                "type_scale": 2,
                "nullable": False,
                "position": 0,
            }
        ],
    }


def client():
    # All transport methods are replaced; no test can contact the provider or read a token.
    value = object.__new__(DatabricksFixtureClient)
    value.allowed_catalogs = frozenset({"owned"})
    return value


class ManagedFixtureTests(unittest.TestCase):
    def test_managed_comparison_preserves_logical_columns_and_ownership(self):
        # Native storage and provider-managed properties differ while the synthetic schema stays equivalent.
        expected = payload()
        actual = copy.deepcopy(expected)
        actual.update(
            table_type="MANAGED",
            data_source_format="DELTA",
            storage_location="s3://managed/location",
        )
        actual["properties"].pop("demo.csv.header")
        actual["properties"]["delta.minReaderVersion"] = "1"
        actual["properties"]["clusterByAuto"] = "true"
        actual["properties"]["spark.sql.statistics.numRows"] = "5"
        actual["properties"]["io.unitycatalog.tableId"] = "provider-id"
        actual["columns"][0].update(type_precision=0, type_scale=0)
        self.assertTrue(client().matches(actual, expected))
        actual["properties"]["human.changed"] = "yes"
        self.assertFalse(client().matches(actual, expected))

    def test_cross_catalog_mutation_is_rejected_before_sql(self):
        # An allowed table name never grants authority to another catalog.
        fixture = client()
        calls = []
        fixture.execute_sql = lambda statement: calls.append(statement)
        with self.assertRaises(ValueError):
            fixture.request("DELETE", "/tables/other.fixture.records")
        self.assertEqual(calls, [])

    def test_managed_creation_uses_delta_and_quoted_identifiers(self):
        # Provider writes must not attempt CSV table registration on Databricks.
        fixture = client()
        calls = []
        fixture.execute_sql = lambda statement: calls.append(statement)
        fixture.request("POST", "/tables", payload())
        self.assertEqual(len(calls), 1)
        self.assertIn("CREATE TABLE `owned`.`fixture`.`records`", calls[0])
        self.assertIn("USING DELTA", calls[0])
        self.assertNotIn("demo.csv.header", calls[0])

    def test_data_completion_is_idempotent_and_checks_five_rows(self):
        # The hook also runs when a resumed journal finds a table whose CREATE already committed.
        fixture = client()
        calls = []

        def execute(statement):
            # Count readbacks prove repeated completion does not silently retain the wrong amount of data.
            calls.append(statement)
            return {"result": {"data_array": [["5"]]}}

        fixture.execute_sql = execute
        fixture.after_create("tables", "owned.fixture.records", payload(), 5)
        fixture.after_create("tables", "owned.fixture.records", payload(), 5)
        self.assertEqual(len(calls), 4)
        self.assertIn("WHERE NOT EXISTS", calls[0])

    def test_wrong_row_count_refuses_journal_completion(self):
        # A partial or externally altered table must remain an unresolved creation intent.
        fixture = client()
        fixture.execute_sql = lambda statement: {"result": {"data_array": [["6"]]}}
        with self.assertRaises(RuntimeError):
            fixture.after_create("tables", "owned.fixture.records", payload(), 5)

    def test_catalog_generation_evidence_is_explicit(self):
        # Missing catalog UUIDs do not become invented native identifiers.
        fixture = client()
        first = {"name": "owned", "created_at": 100, "metastore_id": "metastore"}
        second = dict(first, created_at=200)
        self.assertTrue(
            fixture.provider_id("catalogs", first).startswith("dbx:catalog:generation:")
        )
        self.assertNotEqual(
            fixture.provider_id("catalogs", first),
            fixture.provider_id("catalogs", second),
        )
