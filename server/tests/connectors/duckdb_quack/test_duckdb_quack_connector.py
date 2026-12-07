"""Controlled Quack transport/metadata contracts, separate from opt-in live tests."""

from contextlib import nullcontext
from typing import cast

import pytest

pytest.importorskip(
    "duckdb",
    reason="DuckDB connector tests require the duckdb driver",
    exc_type=ModuleNotFoundError,
)

import duckdb
from pydantic import SecretStr, ValidationError

from app.connectors import DiscoveryScope, create_default_registry
from app.connectors.duckdb_quack import queries
from app.connectors.duckdb_quack.configuration import (
    DuckDBQuackConnectionOptions,
    endpoint,
)
from app.connectors.duckdb_quack.connector import (
    DuckDBQuackMetadataConnector,
    QuackExtensionError,
    literal,
    source_error,
)
from app.connectors.duckdb_quack.mapping import (
    DuckDBQuackSyncPolicy,
    external_id,
    qualified_name,
)
from app.connectors.errors import ConnectorCancelledError, ConnectorDiscoveryError
from app.source_systems.schemas import SourceSystemConnectionCreate
from tests.connectors.sql_server.test_sql_server_connector import (
    configuration as base_configuration,
)
from tests.connectors.sql_server.test_sql_server_connector import (
    object_list,
    object_value,
)


def configuration(**changes):
    # Synthetic credentials remain separate from any live token supplied via environment variables.
    return base_configuration(
        **{
            "connector_type": "duckdb",
            "port": 9494,
            "database_name": None,
            "username": "token",
            "connection_options_json": {
                "tls": False,
                "schemas": ["Sales Ops", "second"],
                "include_view_definitions": True,
            },
            **changes,
        }
    )


class Catalog:
    def __init__(self):
        # Controlled errors prove incomplete scopes cannot authorize missing reconciliation.
        self.calls = []
        self.denied = False
        self.missing = False
        self.changed = False
        self.relations = 0

    def rows(self, connection, query, **names):
        # Only transport is replaced; real scope selection, identities and normalization are exercised.
        self.calls.append((query, names))
        if query == queries.CATALOGS:
            return iter([dict(name="remote", provider_oid=3)])
        if query == queries.SCHEMAS:
            return iter(
                [
                    dict(name=name, provider_oid=i)
                    for i, name in enumerate(["Sales Ops", "second"])
                ]
            )
        if query == queries.RELATIONS:
            if self.denied and names["schema"] == "Sales Ops":
                raise duckdb.IOException("403 forbidden secret")
            self.relations += 1
            return iter(
                [
                    dict(
                        name="Orders /#",
                        kind="view" if names["schema"] == "second" else "table",
                        provider_oid=5 + int(self.changed and self.relations > 1),
                        description="Provider comment",
                    )
                ]
            )
        if query == queries.COLUMNS:
            return iter(
                []
                if self.missing
                else [
                    dict(
                        name="ID",
                        position=1,
                        description="Column comment",
                        data_type="BIGINT",
                        is_nullable=False,
                    ),
                    dict(
                        name="Nested",
                        position=2,
                        data_type='STRUCT("a b" INTEGER, ids BIGINT[])',
                        is_nullable=True,
                    ),
                ]
            )
        if query == queries.CONSTRAINTS:
            return iter(
                [
                    dict(
                        constraint_name="pk",
                        constraint_type="PRIMARY KEY",
                        constraint_column_names=["ID", "Nested"],
                    )
                ]
            )
        if query == queries.FOREIGN_KEYS:
            return iter(
                [
                    dict(
                        constraint_name="fk",
                        source_column=name,
                        ordinal_position=i,
                        target_catalog="remote",
                        target_schema="Sales Ops",
                        target_table="Orders /#",
                        target_column=name,
                        update_rule="NO ACTION",
                        delete_rule="NO ACTION",
                    )
                    for i, name in enumerate(["ID", "Nested"], 1)
                ]
            )
        if query == queries.DEFINITION:
            return iter([dict(definition="CREATE VIEW example AS SELECT 1")])
        if query == queries.INDEXES:
            return iter(
                [
                    dict(
                        index_name="idx",
                        expressions="ID",
                        is_unique=True,
                        is_primary=False,
                    )
                ]
            )
        if query == queries.CONTEXT:
            return iter([dict(ok=1, server_version="v2.0.0", remote_catalog="remote")])
        raise AssertionError(query)


def controlled(monkeypatch, **changes):
    # Keep the production adapter while making failure cases deterministic and file independent.
    adapter = DuckDBQuackMetadataConnector(
        configuration(**changes),
        SecretStr("synthetic-token"),
        source_system_code="source",
        batch_size=1,
    )
    catalog = Catalog()
    monkeypatch.setattr(adapter, "_connect", lambda: nullcontext(object()))
    monkeypatch.setattr(adapter, "_rows", catalog.rows)
    return adapter, catalog


@pytest.mark.usefixtures("connector_registry_drivers")
def test_registry_scope_comments_ordered_keys_and_native_types(monkeypatch):
    # Identical names across schemas retain distinct locators and ordered composite foreign-key mappings.
    adapter, catalog = controlled(monkeypatch)
    batches = list(adapter.discover(DiscoveryScope()))
    assets = [asset for batch in batches for asset in batch.assets]
    assert len(assets) == 9 and len({a.external_id for a in assets}) == 9
    assert "duckdb" in create_default_registry().registered_types()
    assert all("memory" not in a.external_qualified_name for a in assets)
    column = next(a for a in assets if a.name == "Nested")
    assert column.attributes["native_type"] == 'STRUCT("a b" INTEGER, ids BIGINT[])'
    assert column.metadata_json is not None
    assert column.metadata_json["position"] == 2
    table = next(a for a in assets if a.asset_type_code == "table")
    assert table.description == "Provider comment"
    assert table.metadata_json is not None
    assert object_value(table.metadata_json["primary_key"])[
        "constraint_column_names"
    ] == [
        "ID",
        "Nested",
    ]
    edge = next(
        edge
        for batch in batches
        for edge in batch.relationships
        if edge.relationship_type_code == "foreign_key"
    )
    assert edge.metadata_json is not None
    key = object_list(edge.metadata_json["foreign_keys"])[0]
    assert [m["ordinal_position"] for m in object_list(key["column_mappings"])] == [
        1,
        2,
    ]
    assert all(e.status == "complete" for b in batches for e in b.enumerations)
    assert catalog.calls


@pytest.mark.parametrize(
    "native",
    [
        "DECIMAL(12,2)",
        "JSON",
        "TIMESTAMP WITH TIME ZONE",
        "INTEGER[]",
        "INTEGER[3]",
        "MAP(VARCHAR, BIGINT)",
        "ENUM('a', 'b')",
    ],
)
def test_native_types_not_lossily_normalized(monkeypatch, native):
    # Metadata carries the complete native representation, including complex types absent from the demo.
    adapter, catalog = controlled(monkeypatch)
    original = catalog.rows

    def types(connection, query, **names):
        # Remote native type text must survive the full normalization path without lossy scalar coercion.
        rows = original(connection, query, **names)
        return (
            iter([{**row, "data_type": native} for row in rows])
            if query == queries.COLUMNS
            else rows
        )

    monkeypatch.setattr(adapter, "_rows", types)
    columns = [
        a
        for b in adapter.discover(DiscoveryScope())
        for a in b.assets
        if a.asset_type_code == "column"
    ]
    assert columns and all(a.attributes["native_type"] == native for a in columns)


@pytest.mark.parametrize("mode", ["denied", "missing", "changed"])
def test_incomplete_scope_never_complete(monkeypatch, mode):
    # Detail failures, permission denial and observed DDL races cannot mark unseen assets missing.
    adapter, catalog = controlled(monkeypatch)
    setattr(catalog, mode, True)
    batches = list(adapter.discover(DiscoveryScope()))
    assert any(b.warnings for b in batches)
    assert any(e.status != "complete" for b in batches for e in b.enumerations)
    if mode == "denied":
        assert any(a.asset_type_code == "view" for b in batches for a in b.assets)


def test_filter_before_child_traversal_and_definitions_opt_in(monkeypatch):
    # Source policy gates apply before remote child queries; definitions remain opt-in.
    adapter, catalog = controlled(
        monkeypatch,
        connection_options_json={"tls": False, "include_view_definitions": False},
    )
    adapter.container_filter = lambda a: a.name != "Sales Ops"
    assets = [a for b in adapter.discover(DiscoveryScope()) for a in b.assets]
    assert not any(
        q == queries.RELATIONS and n["schema"] == "Sales Ops" for q, n in catalog.calls
    )
    assert not any(q == queries.DEFINITION for q, _ in catalog.calls)
    assert not any(a.asset_type_code == "table" for a in assets)
    catalog.calls.clear()
    assert not [
        a
        for b in adapter.discover(DiscoveryScope(catalogs=("absent",)))
        for a in b.assets
    ]


def test_remote_execution_binding_original_names_and_cleanup():
    # A local decoy catalog must never satisfy metadata discovery; all SQL is carried by quack_query.
    adapter = DuckDBQuackMetadataConnector(
        configuration(), SecretStr("synthetic-token"), source_system_code="source"
    )

    class Client:
        description = [("name",)]

        def execute(self, query, params):
            # Credentials and endpoint are bound values, never interpolated SQL.
            assert query.startswith("SELECT * FROM quack_query(")
            assert params[1] == "SELECT * FROM x WHERE name='O''Brien /#'"
            assert (
                params[2] == "synthetic-token"
                and params[3] is True
                and params[4] is None
            )
            return self

        def fetchmany(self, size):
            # No client-local metadata rows are available through this transport.
            return []

    assert (
        list(
            adapter._rows(
                cast(duckdb.DuckDBPyConnection, Client()),
                "SELECT * FROM x WHERE name={name}",
                name="O'Brien /#",
            )
        )
        == []
    )
    assert literal("x'; DROP TABLE y;--") == "'x''; DROP TABLE y;--'"
    assert endpoint("::1", 9494) == "quack:[::1]:9494"


def test_runtime_load_only_closes_on_failure_and_cancel(monkeypatch):
    # Extension failures and cooperative cancellation still close the dedicated local client.
    closed = []

    class Client:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            closed.append(True)

        def execute(self, query, *params):
            assert not query.startswith("INSTALL")
            raise duckdb.IOException("missing extension")

    def connect(*args, **kwargs):
        # File access and executable downloads are prohibited in the runtime connection path.
        assert args == (":memory:",)
        assert kwargs["config"]["autoinstall_known_extensions"] is False
        assert kwargs["config"]["autoload_known_extensions"] is False
        return Client()

    monkeypatch.setattr(duckdb, "connect", connect)
    adapter = DuckDBQuackMetadataConnector(
        configuration(), SecretStr("synthetic-token"), source_system_code="source"
    )
    with pytest.raises(QuackExtensionError):
        adapter.test_connection()
    assert closed == [True]
    adapter.cancelled = lambda: True
    with pytest.raises(ConnectorCancelledError):
        list(adapter._rows(cast(duckdb.DuckDBPyConnection, None), queries.CATALOGS))


@pytest.mark.parametrize(
    "host,options",
    [
        ("remote.example", {"tls": False}),
        ("localhost", {"tls": False, "ssl_fingerprint": "a" * 64}),
        ("bad/path", {}),
        ("localhost", {"http_timeout": 0}),
        ("localhost", {"ssl_fingerprint": "bad"}),
    ],
)
def test_invalid_configuration(host, options):
    # Reject unsafe endpoints and transport before credentials leave the API.
    with pytest.raises((ValidationError, ValueError)):
        SourceSystemConnectionCreate(
            connector_type="duckdb",
            host=host,
            port=9494,
            connection_options_json=options,
        )


def test_token_configuration_locator_identity_and_sanitized_errors():
    # No SQL username is required and read responses never include a token; locators are encoded per component.
    request = SourceSystemConnectionCreate(
        connector_type="duckdb",
        host="localhost",
        port=9494,
        password=SecretStr("synthetic-token"),
        connection_options_json=DuckDBQuackConnectionOptions(tls=False),
    )
    assert request.username == "token" and "password" not in request.model_dump()
    assert DuckDBQuackConnectionOptions().tls
    assert DuckDBQuackConnectionOptions(
        ssl_fingerprint="ab" * 32
    ).ssl_fingerprint == ":".join(["AB"] * 32)
    identity = qualified_name("source", "remote", "Mixed /#", "Orders")
    policy = DuckDBQuackSyncPolicy("source", DiscoveryScope(), {})
    adapter = DuckDBQuackMetadataConnector(
        configuration(), SecretStr("synthetic-token"), source_system_code="source"
    )
    assert (
        policy.identity(
            adapter._asset("table", dict(name="Orders"), "remote", "Mixed /#")
        )[0]
        == "remote"
    )
    assert "%2F" in identity
    assert external_id("source", "table", "r", "s", "x") == external_id(
        "source", "view", "r", "s", "x"
    )
    with pytest.raises(ConnectorDiscoveryError):
        policy.scope_root(qualified_name("other", "remote"))
    for message, code in [
        ("401 unauthorized synthetic-token", "authentication_failed"),
        ("403 forbidden", "permission_denied"),
        ("SSL certificate", "certificate_validation_failed"),
        ("timed out", "request_timeout"),
        ("request interrupted", "request_interrupted"),
        ("version mismatch", "protocol_incompatible"),
        ("unreachable synthetic-token", "connection_unavailable"),
    ]:
        error = source_error(duckdb.IOException(message))
        assert error.error_code == code and "synthetic-token" not in str(error)


def test_successful_empty_schema_and_omitted_comments(monkeypatch):
    # A fully enumerated empty schema is distinct from unavailable detail; missing comments do not clear overrides.
    adapter, catalog = controlled(monkeypatch)
    original = catalog.rows

    def empty(connection, query, **names):
        # Only relation enumeration is empty; the remote catalog and selected schemas remain accessible.
        return (
            iter([])
            if query == queries.RELATIONS
            else original(connection, query, **names)
        )

    monkeypatch.setattr(adapter, "_rows", empty)
    batches = list(adapter.discover(DiscoveryScope()))
    assert not any(batch.warnings for batch in batches)
    assert (
        len([e for b in batches for e in b.enumerations if e.status == "complete"]) == 2
    )
    asset = adapter._asset(
        "table",
        {"name": "No source comment", "description": None},
        "remote",
        "Sales Ops",
    )
    assert "description" not in asset.model_fields_set


def test_requested_database_scope_narrows_remote_catalogs(monkeypatch):
    # Legacy database-scoped scan requests can narrow a catalog adapter but cannot bypass its configured selection.
    adapter, catalog = controlled(monkeypatch)
    batches = list(adapter.discover(DiscoveryScope(databases=("outside",))))
    assert not any(b.assets for b in batches)
    assert any("selected_catalog_unavailable" in b.warnings for b in batches)
    assert not any(q == queries.SCHEMAS for q, _ in catalog.calls)
