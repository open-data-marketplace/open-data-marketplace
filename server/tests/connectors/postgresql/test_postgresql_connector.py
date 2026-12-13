"""PostgreSQL mapping contracts and controlled metadata failures; no source demo mutations."""

from contextlib import nullcontext
from datetime import datetime

import pytest

pytest.importorskip(
    "psycopg",
    reason="PostgreSQL connector tests require the psycopg driver",
    exc_type=ModuleNotFoundError,
)

import psycopg
from pydantic import SecretStr, ValidationError

from app.connectors import DiscoveryScope, create_default_registry
from app.connectors.errors import ConnectorDiscoveryError
from app.connectors.postgresql import queries
from app.connectors.postgresql.connector import (
    PostgreSQLMetadataConnector,
    source_error,
)
from app.connectors.postgresql.mapping import PostgreSQLSyncPolicy, qualified_name
from app.source_systems.schemas import (
    SourceSystemConnectionCreate,
    SourceSystemConnectionRead,
)


def configuration(**changes):
    # Test credentials are deliberately synthetic and never copied from local integration configuration.
    values = dict(
        id=1,
        source_system_id=1,
        connector_type="postgresql",
        host="localhost",
        port=5432,
        database_name="test db",
        username="metadata_reader",
        ssl_mode="disable",
        is_enabled=True,
        credentials_configured=True,
        credential_version=1,
        connection_options_json={},
        created_at=datetime.now(),
        updated_at=datetime.now(),
        last_connection_test_at=None,
        last_connection_test_status=None,
        last_connection_test_message=None,
    )
    values.update(changes)
    return SourceSystemConnectionRead.model_validate(values)


class Rows:
    def __init__(self, rows, catalog=None):
        # Cursors retain independent offsets, as when querying columns while a relation cursor is open.
        self.rows, self.offset = rows, 0
        self.catalog = catalog

    def __enter__(self):
        # Named source cursors own their bounded result window independently of nested queries.
        return self

    def __exit__(self, *args):
        return False

    def execute(self, query, parameters=()):
        # Keep the existing controlled provider responses while exercising real cursor-based discovery flow.
        assert self.catalog is not None
        self.rows = self.catalog.execute(query, parameters).rows
        return self

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows

    def fetchmany(self, count):
        result = self.rows[self.offset : self.offset + count]
        self.offset += len(result)
        return result


class Catalog:
    def __init__(self, failure=False):
        # Two schemas deliberately share a relation name; all four supported relation kinds are represented.
        self.calls, self.failure = [], failure

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def transaction(self):
        return nullcontext()

    def cursor(self, *, name):
        # The adapter requests server-side windows instead of materializing a complete catalogue in execute().
        assert name.startswith("marketplace_")
        return Rows([], self)

    def close(self):
        # A refused metadata response cannot keep cleanup waiting on an untrusted source.
        self.closed = True

    def execute(self, query, parameters=()):
        self.calls.append((query, parameters))
        if query == queries.DATABASE:
            return Rows([dict(oid=1, name="test db", description="Database comment")])
        if query == queries.SCHEMAS:
            return Rows(
                [
                    dict(
                        oid=i, name=name, description="Schema comment", accessible=True
                    )
                    for i, name in [(2, "Sales/2026"), (3, "insurance")]
                ]
            )
        if query == queries.RELATION_COUNTS:
            # The count query sees the same selected schema IDs and kinds as discovery.
            ids = parameters[0]
            tables = (2 if 2 in ids else 0) + (1 if 3 in ids else 0)
            return Rows(
                [
                    dict(kind="r", total=tables),
                    dict(kind="v", total=2 if 2 in ids else 0),
                ]
            )
        if query == queries.RELATIONS:
            if self.failure and parameters == (2,):
                raise psycopg.errors.InsufficientPrivilege(
                    "private provider diagnostic"
                )
            kinds = (
                [(10, "r"), (11, "p"), (12, "v"), (13, "m")]
                if parameters == (2,)
                else [(20, "r")]
            )
            return Rows(
                [
                    dict(
                        oid=oid,
                        name="Mixed Name" if kind == "r" else kind,
                        kind=kind,
                        is_partition=False,
                        description="Source comment",
                        accessible=True,
                    )
                    for oid, kind in kinds
                ]
            )
        if query == queries.KEYS:
            return Rows(
                [
                    dict(
                        oid=30,
                        name="pk",
                        kind="p",
                        columns=["ID"],
                        target_schema=None,
                        target_table=None,
                    )
                ]
                if parameters == (10,)
                else []
            )
        if query == queries.COLUMNS:
            return Rows(
                [
                    dict(
                        position=1,
                        name="ID",
                        native_type="numeric(12,2)",
                        data_type="numeric",
                        nullable=False,
                        default_expression="1",
                        identity_generation="a",
                        generated="",
                        description="Column comment",
                    )
                ]
            )
        if query == queries.DEFINITION:
            return Rows([dict(definition="SELECT 1")])
        return Rows([])


def adapter(monkeypatch, **changes):
    # The controlled catalog exercises the real adapter mapping and batching, not fabricated success HTTP responses.
    result = PostgreSQLMetadataConnector(
        configuration=configuration(**changes),
        password=SecretStr("synthetic"),
        source_system_code="pg_test",
        batch_size=1,
    )
    catalog = Catalog()
    monkeypatch.setattr(result, "_connect", lambda: catalog)
    return result, catalog


@pytest.mark.usefixtures("connector_registry_drivers")
def test_postgresql_validation_registry_and_secret_masking():
    values = dict(
        connector_type="postgresql",
        host="localhost",
        port=5432,
        database_name="demo",
        username="reader",
        ssl_mode="disable",
        password="synthetic",
    )
    assert "postgresql" in create_default_registry().registered_types()
    request = SourceSystemConnectionCreate.model_validate(
        {**values, "connection_options_json": {"schemas": ["customer", "insurance"]}}
    )
    assert "synthetic" not in request.model_dump_json()
    assert "password" not in request.model_dump()
    for changes in (
        {"database_name": None},
        {"ssl_mode": "disabled"},
        {"connection_options_json": {"statement_timeout": 0}},
    ):
        with pytest.raises(ValidationError):
            SourceSystemConnectionCreate.model_validate({**values, **changes})


def test_mixed_relations_comments_types_keys_and_pagination(monkeypatch):
    connector, catalog = adapter(monkeypatch)
    batches = list(connector.discover(DiscoveryScope()))
    assets = [asset for batch in batches for asset in batch.assets]
    assert batches[-1].is_complete
    assert len({asset.external_id for asset in assets}) == len(assets) == 13
    assert {asset.asset_type_code for asset in assets} == {
        "database",
        "schema",
        "table",
        "view",
        "column",
    }
    materialized = next(a for a in assets if a.name == "m")
    assert (
        materialized.asset_type_code == "view"
        and materialized.attributes["view_type"] == "materialized"
    )
    column = next(a for a in assets if a.asset_type_code == "column")
    assert (
        column.attributes["native_type"] == "numeric(12,2)"
        and column.description == "Column comment"
    )
    assert column.metadata_json is not None
    assert column.metadata_json["identity_generation"] == "a"
    assert not any(query == queries.DEFINITION for query, _ in catalog.calls)
    assert not any(
        edge.relationship_type_code == "data_flow"
        for batch in batches
        for edge in batch.relationships
    )
    assert any(
        item.status == "complete" for batch in batches for item in batch.enumerations
    )


def test_schema_selection_definitions_and_safe_encoded_identities(monkeypatch):
    connector, catalog = adapter(
        monkeypatch,
        connection_options_json={
            "schemas": ["Sales/2026"],
            "include_view_definitions": True,
        },
    )
    batches = list(connector.discover(DiscoveryScope()))
    assets = [a for b in batches for a in b.assets]
    assert not any("insurance" in a.external_qualified_name for a in assets)
    assert any("Sales%2F2026" in a.external_qualified_name for a in assets)
    assert sum(query == queries.DEFINITION for query, _ in catalog.calls) == 2
    policy = PostgreSQLSyncPolicy(
        "pg_test", DiscoveryScope(), {"schemas": ["Sales/2026"]}
    )
    for asset in assets:
        assert policy.identity(asset) == ("test db", asset.external_id)
    with pytest.raises(ConnectorDiscoveryError):
        policy.scope_root(qualified_name("another_source", "test db"))


def test_partial_permission_failure_keeps_healthy_schema_complete(monkeypatch):
    connector, catalog = adapter(monkeypatch)
    catalog.failure = True
    batches = list(connector.discover(DiscoveryScope()))
    statuses = {
        item.container_identity: item.status
        for batch in batches
        for item in batch.enumerations
    }
    assert statuses[qualified_name("pg_test", "test db", "Sales/2026")] == "incomplete"
    assert statuses[qualified_name("pg_test", "test db", "insurance")] == "complete"
    assert any(batch.warnings for batch in batches)


def test_empty_requested_scope_never_expands_and_excluded_schema_is_not_traversed(
    monkeypatch,
):
    connector, catalog = adapter(monkeypatch)
    assets = [
        a for b in connector.discover(DiscoveryScope(schemas=())) for a in b.assets
    ]
    assert [a.asset_type_code for a in assets] == ["database"]
    catalog.calls.clear()
    connector.container_filter = lambda item: item.name != "Sales/2026"
    list(connector.discover(DiscoveryScope()))
    assert not any(q == queries.RELATIONS and args == (2,) for q, args in catalog.calls)


def test_repeated_mapping_is_stable_and_errors_are_sanitized(monkeypatch):
    connector, _ = adapter(monkeypatch)

    def observed():
        return [
            (a.external_id, a.external_qualified_name)
            for b in connector.discover(DiscoveryScope())
            for a in b.assets
        ]

    assert observed() == observed()
    error = source_error(
        psycopg.OperationalError("password authentication failed: synthetic secret")
    )
    assert "authentication" in str(error) and "synthetic" not in str(error)


def test_composite_keys_cross_schema_direction_and_out_of_scope_targets(monkeypatch):
    # Multiple constraints between the same pair share one structural edge with ordered composite mappings.
    connector, catalog = adapter(monkeypatch)
    execute = catalog.execute

    def composite(query, parameters=()):
        if query == queries.KEYS and parameters == (10,):
            return Rows(
                [
                    dict(oid=30, name="pk", kind="p", columns=["ID", "Other"]),
                    *[
                        dict(
                            oid=oid,
                            name=f"fk_{oid}",
                            kind="f",
                            columns=["ID", "Other"],
                            target_columns=["ID", "Other"],
                            target_schema="insurance",
                            target_table="Mixed Name",
                        )
                        for oid in (31, 32)
                    ],
                ]
            )
        return execute(query, parameters)

    monkeypatch.setattr(catalog, "execute", composite)
    edges = [
        edge
        for batch in connector.discover(DiscoveryScope())
        for edge in batch.relationships
        if edge.relationship_type_code == "foreign_key"
    ]
    assert len(edges) == 1
    edge = edges[0]
    assert edge.source_external_qualified_name == qualified_name(
        "pg_test", "test db", "Sales/2026", "Mixed Name"
    )
    assert edge.target_external_qualified_name == qualified_name(
        "pg_test", "test db", "insurance", "Mixed Name"
    )
    assert edge.metadata_json is not None
    constraints = edge.metadata_json["foreign_keys"]
    assert isinstance(constraints, list) and len(constraints) == 2
    first = constraints[0]
    assert isinstance(first, dict) and first["column_mappings"] == [
        {"source_column": "ID", "target_column": "ID", "ordinal_position": 1},
        {"source_column": "Other", "target_column": "Other", "ordinal_position": 2},
    ]
    narrow = list(connector.discover(DiscoveryScope(schemas=("Sales/2026",))))
    assert not any(
        edge.relationship_type_code == "foreign_key"
        for batch in narrow
        for edge in batch.relationships
    )


def test_driver_uses_keyword_parameters_and_bounded_timeouts(monkeypatch):
    # SQL-looking names are passed intact to libpq, never composed into SQL or a connection URL.
    config = configuration(
        database_name="demo'; select 1 --",
        connection_options_json={"connect_timeout": 3, "statement_timeout": 1000},
    )
    connector = PostgreSQLMetadataConnector(
        configuration=config,
        password=SecretStr("synthetic"),
        source_system_code="pg_test",
    )
    captured = {}

    def connect(cls, **kwargs):
        captured.update(kwargs)
        return Catalog()

    monkeypatch.setattr(psycopg.Connection, "connect", classmethod(connect))
    connector._connect()
    assert captured["dbname"] == "demo'; select 1 --"
    assert captured["connect_timeout"] == 3
    assert (
        captured["options"]
        == "-c statement_timeout=1000 -c default_transaction_read_only=on"
    )


def test_absent_comments_and_cancellation_cannot_clear_or_certify_scope(monkeypatch):
    # Omitted source comments preserve existing descriptions and cancellation cannot emit success coverage.
    from app.connectors.errors import ConnectorCancelledError

    connector, _ = adapter(monkeypatch)
    asset = connector._asset(
        "database", "test db", dict(name="test db", oid=1, description=None)
    )
    assert "description" not in asset.model_fields_set
    connector.cancelled = lambda: True
    observed = []
    with pytest.raises(ConnectorCancelledError):
        for batch in connector.discover(DiscoveryScope()):
            observed.append(batch)
    assert not any(batch.is_complete for batch in observed)


def test_complete_schema_covers_removed_relation_columns_but_respects_requested_kinds(
    monkeypatch,
):
    # Complete scope evidence reaches deleted relation descendants; view-only scans must not mark table columns missing.
    connector, _ = adapter(monkeypatch)
    batches = list(connector.discover(DiscoveryScope(include_relationships=False)))
    assert not any(batch.relationships for batch in batches)
    schema = qualified_name("pg_test", "test db", "insurance")
    removed = qualified_name(
        "pg_test", "test db", "insurance", "removed relation", "old column"
    )
    evidence = next(
        item
        for batch in batches
        for item in batch.enumerations
        if item.container_identity == schema
    )
    assert evidence.status == "complete" and evidence.covers(removed, "column")
    policy = PostgreSQLSyncPolicy("pg_test", DiscoveryScope(include_tables=False), {})
    assert not policy.includes_missing(
        "column",
        removed,
        {"connector_type": "postgresql", "container_type": "table"},
        {"test db"},
    )
    assert policy.includes_missing(
        "column",
        removed,
        {"connector_type": "postgresql", "container_type": "view"},
        {"test db"},
    )


def test_live_work_counts_only_the_selected_tables(monkeypatch):
    # A policy-held schema and disabled views stay outside the table denominator.
    connector, catalog = adapter(monkeypatch)
    connector.report_work = True
    connector.container_filter = lambda item: item.name != "insurance"
    batches = list(connector.discover(DiscoveryScope(include_views=False)))
    work = next(batch.work for batch in batches if batch.work is not None)
    assert (work.unit, work.total, work.completed) == ("tables", 2, 0)
    assert (queries.RELATION_COUNTS, ([2],)) in catalog.calls
    assert (
        sum(
            item.asset_type_code == "table"
            for batch in batches
            for item in batch.assets
        )
        == 2
    )
