"""Native discovery must read SQL metadata without adopting REST metadata values."""

from contextlib import contextmanager
from types import SimpleNamespace
from typing import cast

import httpx2 as httpx
import pytest

from app.connectors.errors import ConnectorConfigurationError
from app.unity_catalog.configuration import UnityCatalogConnectionOptions
from app.unity_catalog.sql_warehouse.metadata import NativeMetadataReader


def test_serial_discovery_keeps_shared_provider_budget(monkeypatch):
    # A serial performance control must obey the same provider limits as concurrent catalog workers.
    from app.unity_catalog.connector.staging import UnityStagedDiscovery
    from app.unity_catalog.sync import concurrency

    state = SimpleNamespace(dispatch={"enabled": False}, phase="discovery")

    @contextmanager
    def factory():
        # Read only the frozen dispatch setting; no database is needed to exercise this scheduling decision.
        yield SimpleNamespace(get_one=lambda *_: state)

    discovery = SimpleNamespace(
        store=SimpleNamespace(factory=factory, context=SimpleNamespace(run_id=1))
    )
    installed = []
    monkeypatch.setattr(concurrency, "install_budget", installed.append)
    concurrency.coordinate(cast(UnityStagedDiscovery, discovery))
    assert installed == [discovery]


def reader(monkeypatch, rows):
    # Keep transport tests independent from provider credentials and real warehouse execution.
    instance = object.__new__(NativeMetadataReader)
    instance.options = UnityCatalogConnectionOptions()
    instance.catalogs = None
    instance._identity_indexes = {}
    instance.before_request = None
    calls = []

    def query(statement, parameters):
        # Record actual query boundaries so catalog names cannot become SQL fragments.
        calls.append((statement, parameters))
        return rows if "information_schema.tables" in statement else []

    monkeypatch.setattr(instance, "query", query)
    monkeypatch.setattr(
        instance,
        "_get",
        lambda *args: {"table_id": "opaque-id", "comment": "REST must not win"},
    )
    return instance, calls


def test_native_table_metadata_comes_from_sql(monkeypatch):
    # Identity-only REST detail must not replace SQL descriptions or structural metadata.
    instance, calls = reader(
        monkeypatch,
        [
            {
                "table_name": "records",
                "table_type": "MANAGED",
                "comment": "SQL definition",
            }
        ],
    )
    rows, token = instance.read_page("tables", catalog="catalog", schema="schema")
    assert token is None
    assert rows == [
        {
            "name": "records",
            "table_id": "opaque-id",
            "comment": "SQL definition",
            "table_type": "MANAGED",
            "data_source_format": None,
            "columns": [],
        }
    ]
    assert len(calls) == 2
    assert calls[0][1][0]["value"] == "catalog"
    assert "=:catalog" in calls[0][0]


@pytest.mark.parametrize("authoritative_inventory", [False, True])
def test_native_columns_never_use_rest_structural_details(
    monkeypatch, authoritative_inventory
):
    # Visibility limits cannot switch native Column identities from SQL names to REST-only provider IDs.
    from app.unity_catalog.connector.connector import UnityCatalogMetadataConnector
    from app.unity_catalog.connector.mapping import table_asset

    instance, _calls = reader(monkeypatch, [])
    instance._authentication = "bearer"
    instance.authoritative_inventory = authoritative_inventory

    def query(statement, parameters):
        # SQL supplies the complete structural population for this native Table.
        if "information_schema.tables" in statement:
            return [{"table_name": "records", "table_type": "MANAGED"}]
        return [
            {
                "table_name": "records",
                "column_name": "sql_id",
                "data_type": "BIGINT",
                "is_nullable": "NO",
                "ordinal_position": "1",
            }
        ]

    def reject_detail(*_arguments, **_keywords):
        # The shared connector may use REST for opaque object identity, never to substitute Column metadata.
        raise AssertionError("Native column verification must remain SQL-owned")

    monkeypatch.setattr(instance, "query", query)
    monkeypatch.setattr(instance, "get_table", reject_detail)
    rows, _ = instance.read_page("tables", catalog="catalog", schema="schema")
    adapter = object.__new__(UnityCatalogMetadataConnector)
    adapter._client = instance
    table = table_asset(
        "fixture", "catalog", "schema", rows[0], include_relationships=True
    )
    observed, status = adapter.table_columns("catalog", "schema", table, rows[0])
    columns = observed["columns"]
    assert isinstance(columns, list)
    assert [column["name"] for column in columns] == ["sql_id"]
    assert status is None


@pytest.mark.parametrize(
    "operation,token", [("unknown", None), ("tables", "-1"), ("tables", "0;DROP")]
)
def test_invalid_native_pages_fail_before_sql(monkeypatch, operation, token):
    # Malformed checkpoints cannot change query structure or silently fall back to REST.
    instance, calls = reader(monkeypatch, [])
    with pytest.raises(ConnectorConfigurationError):
        instance.read_page(operation, catalog="catalog", schema="schema", token=token)
    assert not calls


def test_statement_receipt_never_projects_query_or_parameters():
    # Performance evidence may retain statement IDs but never credentials or source query text.
    import logging

    from app.core.logging import _foreign_event

    record = logging.makeLogRecord(
        {
            "name": "app.unity_catalog.sql_warehouse.client",
            "msg": "unity.sql_statement",
            "statement_id": "opaque-statement-123",
            "submitted_at": "2026-11-29T17:00:00+00:00",
            "completed_at": "2026-11-29T17:00:01+00:00",
            "succeeded": True,
            "statement": "PRIVATE QUERY",
            "parameters": "PRIVATE PARAMETERS",
            "token": "PRIVATE TOKEN",
        }
    )
    fields = _foreign_event(record, ())
    assert fields["statement_id"] == "opaque-statement-123"
    assert fields["succeeded"] is True
    assert not {"statement", "parameters", "token"} & fields.keys()


def test_concurrent_pages_own_independent_statement_clients(monkeypatch):
    # Catalog workers must not share mutable deadlines or result buffers while metadata queries overlap.
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from pydantic import SecretStr

    from app.unity_catalog.sql_warehouse import metadata

    barrier = Barrier(2)
    clients = []

    class Client:
        def __init__(self, *args, **kwargs):
            # Track transport ownership instead of contacting a real warehouse in this unit regression.
            self.closed = False
            clients.append(self)

        def execute(self, *args, **kwargs):
            # Both callers must reach the warehouse before either result is released.
            barrier.wait(timeout=5)
            return []

        def close(self):
            # Every independently created transport must be released after its page.
            self.closed = True

    monkeypatch.setattr(metadata, "DatabricksSqlClient", Client)
    instance = object.__new__(NativeMetadataReader)
    instance.host, instance.port = "workspace.cloud.databricks.com", 443
    instance.password = SecretStr("synthetic-unit-secret")
    instance.options = UnityCatalogConnectionOptions()
    instance.before_request = None
    instance.cancelled = None
    instance._sql_transport = httpx.MockTransport(lambda request: httpx.Response(200))
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(instance.query, "SELECT 1", []) for _ in range(2)]
        assert [job.result(timeout=10) for job in jobs] == [[], []]
    assert len(clients) == 2
    assert all(client.closed for client in clients)


@pytest.mark.parametrize(
    "code,expected",
    [
        ("authentication_failed", "ConnectorAuthenticationError"),
        ("permission_denied", "ConnectorPermissionError"),
        ("timeout", "ConnectorTimeoutError"),
        ("cancelled", "ConnectorCancelledError"),
        ("warehouse_error", "ConnectorConnectionError"),
        ("incomplete_results", "ConnectorDiscoveryError"),
        ("unavailable", "ConnectorDiscoveryError"),
    ],
)
def test_native_failures_preserve_scan_categories_without_rest_fallback(
    monkeypatch, code, expected
):
    # Operators must see the real SQL failure category rather than an empty or REST-substituted inventory.
    from pydantic import SecretStr

    from app.connectors import errors
    from app.unity_catalog.sql_warehouse import metadata
    from app.unity_catalog.sql_warehouse.client import DatabricksSqlError

    closed = []

    class Client:
        def __init__(self, *args, **kwargs):
            # The failing transport remains local to this metadata page.
            pass

        def execute(self, *args, **kwargs):
            # Emulate only the already-sanitized error, never a provider response body.
            raise DatabricksSqlError(code)

        def close(self):
            # Failure paths still release their transport.
            closed.append(True)

    monkeypatch.setattr(metadata, "DatabricksSqlClient", Client)
    instance = object.__new__(NativeMetadataReader)
    instance.host, instance.port = "workspace.cloud.databricks.com", 443
    instance.password = SecretStr("synthetic-unit-secret")
    instance.options = UnityCatalogConnectionOptions()
    instance.before_request = None
    instance.cancelled = None
    instance._sql_transport = httpx.MockTransport(lambda request: httpx.Response(200))
    with pytest.raises(getattr(errors, expected)):
        instance.read_page("tables", catalog="owned", schema="fixture")
    assert closed == [True]


def test_native_provider_timestamps_keep_their_offset(monkeypatch):
    # Provider timestamps refer to an instant, even when the warehouse renders a non-UTC offset.
    from datetime import UTC, datetime

    instance, _calls = reader(
        monkeypatch,
        [
            {
                "table_name": "records",
                "table_type": "MANAGED",
                "created": "2026-11-29T12:00:00-05:00",
            }
        ],
    )
    rows, _ = instance.read_page(
        "tables", catalog="owned", schema="fixture", include_columns=False
    )
    assert rows[0]["created_at"] == int(
        datetime(2026, 11, 29, 17, tzinfo=UTC).timestamp() * 1000
    )


def test_unknown_column_constraints_are_not_invented(monkeypatch):
    # Redacted or absent constraints must not become a false NOT NULL declaration or a fabricated first position.
    instance, _calls = reader(monkeypatch, [])

    def query(statement, parameters):
        # Exercise the real SQL-to-discovery mapping with missing optional column fields.
        if "information_schema.tables" in statement:
            return [{"table_name": "records", "table_type": "MANAGED"}]
        return [
            {
                "table_name": "records",
                "column_name": "id",
                "data_type": "BIGINT",
                "is_nullable": None,
                "ordinal_position": None,
            }
        ]

    monkeypatch.setattr(instance, "query", query)
    rows, _ = instance.read_page("tables", catalog="owned", schema="fixture")
    columns = rows[0]["columns"]
    assert isinstance(columns, list)
    assert columns[0]["nullable"] is None
    assert columns[0]["position"] is None


@pytest.mark.parametrize("ordinal_base", [0, 1])
def test_sql_column_facets_and_provider_ordinal_conventions(monkeypatch, ordinal_base):
    # Decimal facts and the first column's position must survive both supported provider ordinal conventions.
    instance, _calls = reader(monkeypatch, [])

    def query(statement, parameters):
        # Read a complete two-column table just as the warehouse adapter does in a bounded column page.
        if "information_schema.tables" in statement:
            return [{"table_name": "records", "table_type": "MANAGED"}]
        return [
            {
                "table_name": "records",
                "column_name": name,
                "data_type": "DECIMAL",
                "full_data_type": "decimal(12,2)",
                "numeric_precision": "12",
                "numeric_scale": "2",
                "is_nullable": "YES",
                "ordinal_position": str(index + ordinal_base),
            }
            for index, name in enumerate(("amount", "balance"))
        ]

    monkeypatch.setattr(instance, "query", query)
    rows, _ = instance.read_page("tables", catalog="owned", schema="fixture")
    columns = rows[0]["columns"]
    assert isinstance(columns, list)
    assert [c["position"] for c in columns] == [0, 1]
    assert all(c["type_precision"] == 12 and c["type_scale"] == 2 for c in columns)


def test_native_requested_catalogs_are_bound_before_identity_reads(monkeypatch):
    # Exact requested names constrain SQL before any opaque provider identity is fetched.
    instance, calls = reader(monkeypatch, [])
    instance.catalogs = ("CaseSensitive", "name'with_quote")
    identities = []

    def query(statement, parameters):
        # Scope values remain parameters even when their spelling resembles SQL syntax.
        calls.append((statement, parameters))
        assert instance.catalogs is not None
        return [{"catalog_name": name, "comment": None} for name in instance.catalogs]

    def identity(path, parameters):
        # One positive identity listing serves only SQL-selected names; no per-object detail is needed.
        identities.append(path)
        assert path == "/api/2.1/unity-catalog/catalogs"
        assert instance.catalogs is not None
        return {
            "catalogs": [
                {"name": name, "catalog_id": "opaque-" + name}
                for name in instance.catalogs
            ]
        }

    monkeypatch.setattr(instance, "query", query)
    monkeypatch.setattr(instance, "_get", identity)
    rows, token = instance.read_page("catalogs")
    assert token is None
    assert [row["name"] for row in rows] == list(instance.catalogs)
    assert "catalog_name IN (:scope_catalog_0,:scope_catalog_1)" in calls[0][0]
    assert "name'with_quote" not in calls[0][0]
    assert [item["value"] for item in calls[0][1]] == list(instance.catalogs)
    assert len(identities) == 1


def test_native_empty_catalog_selection_cannot_expand_scope(monkeypatch):
    # An explicitly empty selection stays empty rather than reverting to all visible catalogs.
    instance, calls = reader(monkeypatch, [])
    instance.catalogs = ()
    rows, token = instance.read_page("catalogs")
    assert rows == [] and token is None
    assert "WHERE 1=0" in calls[0][0]


def test_native_unscoped_catalogs_keep_full_enumeration(monkeypatch):
    # Mapping-only discovery still receives all SQL-visible namespaces when no request narrows them.
    instance, calls = reader(monkeypatch, [])
    instance.catalogs = None
    instance.read_page("catalogs")
    assert "WHERE" not in calls[0][0]


def test_native_table_rename_keeps_opaque_identity(monkeypatch):
    # A renamed SQL row must still resolve through its current detail endpoint to the same provider identity.
    from app.unity_catalog.connector.mapping import table_asset

    values = [{"table_name": "before", "table_type": "MANAGED", "comment": None}]
    instance, _ = reader(monkeypatch, values)
    before, _ = instance.read_page(
        "tables", catalog="catalog", schema="schema", include_columns=False
    )
    values[0]["table_name"] = "after"
    after, _ = instance.read_page(
        "tables", catalog="catalog", schema="schema", include_columns=False
    )
    first = table_asset(
        "fixture", "catalog", "schema", before[0], include_relationships=True
    )
    renamed = table_asset(
        "fixture", "catalog", "schema", after[0], include_relationships=True
    )
    assert first.external_id == renamed.external_id
    assert first.external_qualified_name != renamed.external_qualified_name


def test_projected_columns_preserve_all_supported_typed_facts(monkeypatch):
    # A provider obeying the actual SELECT projection must still supply every canonical typed column fact.
    instance, _ = reader(monkeypatch, [])
    column = {
        "table_catalog": "catalog",
        "table_schema": "schema",
        "table_name": "first",
        "column_name": "amount",
        "ordinal_position": "0",
        "is_nullable": "NO",
        "full_data_type": "decimal(18,2)",
        "data_type": "DECIMAL",
        "numeric_precision": "18",
        "numeric_scale": "2",
        "comment": "Monetary amount",
        "column_default": "unused provider field",
    }

    def query(statement, parameters):
        # Return only requested columns so a missing projection cannot be hidden by an over-generous fixture.
        if "information_schema.tables" in statement:
            return [{"table_name": "first", "table_type": "MANAGED"}]
        selected = statement.partition(" FROM ")[0].removeprefix("SELECT ").split(",")
        assert "*" not in selected and "column_default" not in selected
        return [{name: column[name] for name in selected}]

    monkeypatch.setattr(instance, "query", query)
    rows, _ = instance.read_page("tables", catalog="catalog", schema="schema")
    assert rows[0]["columns"] == [
        {
            "name": "amount",
            "type_text": "decimal(18,2)",
            "type_name": "DECIMAL",
            "nullable": False,
            "position": 0,
            "comment": "Monetary amount",
            "type_precision": 18,
            "type_scale": 2,
        }
    ]
