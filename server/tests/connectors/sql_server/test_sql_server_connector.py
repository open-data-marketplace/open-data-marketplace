"""Controlled SQL Server catalog contracts; no live demo objects are altered."""

from contextlib import nullcontext
from datetime import datetime

import pytest

pytest.importorskip(
    "pyodbc",
    reason="SQL Server connector tests require the pyodbc driver",
    exc_type=ImportError,
)

import pyodbc
from pydantic import JsonValue, SecretStr, ValidationError

from app.connectors import DiscoveryScope, create_default_registry
from app.connectors.errors import ConnectorCancelledError, ConnectorDiscoveryError
from app.connectors.sql_server import queries
from app.connectors.sql_server.configuration import SQLServerConnectionOptions
from app.connectors.sql_server.connector import (
    SQLServerDriverError,
    SQLServerMetadataConnector,
    native_type,
    source_error,
)
from app.connectors.sql_server.mapping import (
    SQLServerSyncPolicy,
    external_id,
    qualified_name,
)
from app.source_systems.schemas import (
    SourceSystemConnectionCreate,
    SourceSystemConnectionRead,
)


def object_value(value: JsonValue) -> dict[str, JsonValue]:
    # Provider metadata must retain an object shape; malformed test output must fail explicitly.
    assert isinstance(value, dict)
    return value


def object_list(value: JsonValue) -> list[dict[str, JsonValue]]:
    # Validate every ordered key/mapping item rather than silently skipping malformed metadata.
    assert isinstance(value, list)
    return [object_value(item) for item in value]


def configuration(**changes):
    # Every fixture secret is synthetic; live credentials come only from opt-in environment variables.
    now = datetime.now()
    values = dict(
        id=1,
        source_system_id=1,
        connector_type="sql_server",
        host="localhost",
        port=1433,
        database_name="Test DB",
        username="reader",
        ssl_mode=None,
        is_enabled=True,
        connection_options_json={
            "schemas": ["Sales Ops", "second"],
            "include_view_definitions": True,
        },
        credentials_configured=True,
        credential_version=1,
        last_connection_test_at=None,
        last_connection_test_status=None,
        last_connection_test_message=None,
        created_at=now,
        updated_at=now,
    )
    return SourceSystemConnectionRead.model_validate({**values, **changes})


class Rows:
    def __init__(self, values):
        # Simulate bounded SQLAlchemy mapping-result consumption, not HTTP success responses.
        self.values = list(values)

    def mappings(self):
        # Catalog execution returns named provider fields.
        return self

    def __enter__(self):
        # Result cleanup follows the SQLAlchemy context contract.
        return self

    def __exit__(self, *args):
        # Fixtures never suppress connector failures.
        return False

    def fetchmany(self, n):
        # Force multiple batches to exercise cancellation and completion boundaries.
        result, self.values = self.values[:n], self.values[n:]
        return result

    def one(self):
        # Database discovery has exactly one configured root.
        return self.values[0]

    def first(self):
        # A disappeared object is represented by no metadata row.
        return self.values[0] if self.values else None


class Catalog:
    def __init__(self):
        # Two schemas include identical relation names, one view and composite structural keys.
        self.calls = []
        self.forbidden = False
        self.disappeared = False
        self.changed = False
        self.listings = {}

    def execute(self, statement, params=None):
        # Parameter values remain separate from static SQL even for unusual source names.
        query = str(statement)
        params = params or {}
        self.calls.append((query, params))
        if query == queries.DATABASE:
            return Rows([dict(oid=5, name="Test DB")])
        if query == queries.SCHEMAS:
            return Rows(
                [
                    dict(
                        oid=i,
                        name=n,
                        can_view=not (self.forbidden and i == 1),
                        can_select=True,
                        description=None,
                    )
                    for i, n in [(1, "Sales Ops"), (2, "second")]
                ]
            )
        if query == queries.RELATIONS:
            schema = params["schema_id"]
            self.listings[schema] = self.listings.get(schema, 0) + 1
            data = [
                dict(
                    oid=i,
                    name="Mixed Name" if i != 11 else "view",
                    kind="V" if i == 11 else "U",
                    create_date="2026-01-01",
                    accessible=True,
                    description="Provider comment",
                )
                for i in ([10, 11] if schema == 1 else [20])
            ]
            return Rows(
                data[:-1] if self.changed and self.listings[schema] > 1 else data
            )
        if query == queries.COLUMNS:
            return Rows(
                []
                if self.disappeared and params["object_id"] == 10
                else [
                    dict(
                        position=p,
                        name=n,
                        data_type="nvarchar" if p == 1 else "decimal",
                        type_schema="sys",
                        is_user_defined=False,
                        max_length=80,
                        precision=12,
                        scale=2,
                        nullable=p == 2,
                        is_identity=p == 1,
                        is_computed=p == 2,
                        identity_seed="1" if p == 1 else None,
                        identity_increment="1" if p == 1 else None,
                        computed_expression="([amount]*(2))" if p == 2 else None,
                        default_expression="(0)",
                        description="Column comment" if p == 1 else None,
                    )
                    for p, n in [(1, "ID / #%"), (2, "amount")]
                ]
            )
        if query.startswith("SELECT name,create_date"):
            return Rows(
                [
                    dict(
                        name="view" if params["object_id"] == 11 else "Mixed Name",
                        create_date="2026-01-01",
                    )
                ]
            )
        if query == queries.INDEXES:
            return Rows(
                [
                    dict(
                        index_id=1,
                        name="pk",
                        type_desc="CLUSTERED",
                        is_unique=True,
                        is_primary_key=True,
                        is_unique_constraint=False,
                        has_filter=False,
                        filter_definition=None,
                        key_ordinal=i,
                        index_column_id=i,
                        is_descending_key=False,
                        is_included_column=False,
                        column_name=n,
                    )
                    for i, n in [(1, "ID / #%"), (2, "amount")]
                ]
            )
        if query == queries.FOREIGN_KEYS:
            return Rows(
                [
                    dict(
                        oid=30,
                        name="fk",
                        delete_action="NO_ACTION",
                        update_action="CASCADE",
                        is_disabled=False,
                        is_not_trusted=False,
                        ordinal_position=i,
                        source_column=n,
                        target_schema="second",
                        target_table="Mixed Name",
                        target_column=n,
                    )
                    for i, n in [(1, "ID / #%"), (2, "amount")]
                ]
                if params["object_id"] == 10
                else []
            )
        if query == queries.DEFINITION:
            return Rows(
                [dict(definition="SELECT [ID / #%] FROM [Sales Ops].[Mixed Name]")]
            )
        raise AssertionError(query)

    def rollback(self):
        # Failed metadata reads are isolated before another schema begins.
        return None


def adapter(monkeypatch, **changes):
    # Mapping uses the real adapter with only controlled catalog I/O substituted.
    connector = SQLServerMetadataConnector(
        configuration(**changes),
        SecretStr("synthetic"),
        source_system_code="ms_test",
        batch_size=1,
    )
    catalog = Catalog()
    monkeypatch.setattr(connector, "_connection", lambda: nullcontext(catalog))
    return connector, catalog


@pytest.mark.usefixtures("connector_registry_drivers")
def test_sql_server_validation_registry_and_secure_defaults():
    # SQL Server and Azure SQL share one code and require explicit database-level SQL authentication.
    create = SourceSystemConnectionCreate.model_validate(
        dict(
            connector_type="sql_server",
            host="localhost",
            port=1433,
            database_name="Test DB",
            username="reader",
            password=SecretStr("synthetic"),
            connection_options_json={"encrypt": True},
        )
    )
    assert isinstance(create.connection_options_json, SQLServerConnectionOptions)
    assert (
        create.connection_options_json.encrypt
        and not create.connection_options_json.trust_server_certificate
    )
    assert "synthetic" not in create.model_dump_json()
    # Requiring SQL authentication must not change PostgreSQL's existing omitted-username contract.
    minimal = {"host": "localhost", "port": 1433, "database_name": "Test DB"}
    with pytest.raises(ValidationError):
        SourceSystemConnectionCreate.model_validate(
            {**minimal, "connector_type": "sql_server"}
        )
    legacy = SourceSystemConnectionCreate.model_validate(
        {**minimal, "connector_type": "postgresql"}
    )
    assert legacy.username == "metadata_reader"
    for changes in (
        {"database_name": None},
        {"username": ""},
        {"ssl_mode": "disabled"},
        {"connection_options_json": {"encrypt": "yes"}},
        {"connection_options_json": {"schemas": ["a", "a"]}},
    ):
        with pytest.raises(ValidationError):
            SourceSystemConnectionCreate.model_validate(
                {
                    "connector_type": "sql_server",
                    "host": "localhost",
                    "port": 1433,
                    "database_name": "Test DB",
                    "username": "reader",
                    **changes,
                }
            )
    registry = create_default_registry()
    profile = registry.configuration("sql_server")
    assert profile is not None and profile.default_port == 1433
    assert registry.create(
        "sql_server",
        configuration=configuration(),
        password=SecretStr("synthetic"),
        source_system_code="ms_test",
    ).capabilities.supports_indexes


def test_connection_construction_escapes_password_and_keeps_tls_explicit(monkeypatch):
    # Delimiters in credentials stay inside one escaped ODBC value and cannot disable certificate validation.
    connector = SQLServerMetadataConnector(
        configuration(), SecretStr("s;Encrypt=no}word"), source_system_code="ms_test"
    )
    url = connector.connection_url()
    args, _ = url.get_dialect()().create_connect_args(url)
    assert "PWD={s;Encrypt=no}}word}" in args[0]
    assert "Encrypt=yes;TrustServerCertificate=no" in args[0]
    assert "Database=Test DB" in args[0] and "Server=localhost,1433" in args[0]
    monkeypatch.setattr(pyodbc, "drivers", lambda: [])
    with pytest.raises(SQLServerDriverError, match="ODBC Driver 18"):
        connector._engine()


@pytest.mark.parametrize(
    "name,length,precision,scale,expected",
    [
        ("nvarchar", 100, 0, 0, "nvarchar(50)"),
        ("nvarchar", -1, 0, 0, "nvarchar(max)"),
        ("varchar", -1, 0, 0, "varchar(max)"),
        ("varbinary", 16, 0, 0, "varbinary(16)"),
        ("decimal", 9, 12, 2, "decimal(12,2)"),
        ("datetime2", 8, 0, 7, "datetime2(7)"),
        ("time", 5, 0, 3, "time(3)"),
        ("uniqueidentifier", 16, 0, 0, "uniqueidentifier"),
        ("bit", 1, 0, 0, "bit"),
    ],
)
def test_native_type_details(name, length, precision, scale, expected):
    # SQL Server byte lengths and fractional precision must survive normalization.
    assert (
        native_type(
            dict(data_type=name, max_length=length, precision=precision, scale=scale)
        )
        == expected
    )


def test_metadata_hierarchy_composite_keys_comments_and_definitions(monkeypatch):
    # All provider metadata maps through the existing Asset types and structural relationship contract.
    connector, catalog = adapter(monkeypatch)
    batches = list(connector.discover(DiscoveryScope()))
    assets = [a for b in batches for a in b.assets]
    table = next(a for a in assets if a.asset_type_code == "table")
    assert table.description == "Provider comment"
    assert len({a.external_qualified_name for a in assets}) == len(assets) == 12
    assert len({a.external_id for a in assets}) == len(assets)
    assert table.metadata_json is not None
    primary = object_value(table.metadata_json["primary_key"])
    assert [c["name"] for c in object_list(primary["columns"])] == [
        "ID / #%",
        "amount",
    ]
    edge = next(
        r
        for b in batches
        for r in b.relationships
        if r.relationship_type_code == "foreign_key"
    )
    assert edge.source_external_qualified_name.endswith("Sales%20Ops/Mixed%20Name")
    assert edge.target_external_qualified_name.endswith("second/Mixed%20Name")
    assert edge.metadata_json is not None
    foreign_key = object_list(edge.metadata_json["foreign_keys"])[0]
    assert [
        c["ordinal_position"] for c in object_list(foreign_key["column_mappings"])
    ] == [1, 2]
    column = next(a for a in assets if a.asset_type_code == "column")
    assert column.metadata_json is not None
    assert (
        column.attributes["native_type"] == "nvarchar(40)"
        and column.metadata_json["is_identity"]
    )
    assert any(
        a.metadata_json and a.metadata_json.get("view_definition") for a in assets
    )
    assert not any(
        r.relationship_type_code == "data_flow"
        for b in batches
        for r in b.relationships
    )
    assert batches[-1].is_complete and not any(b.warnings for b in batches)
    assert all("Test DB" not in query for query, _ in catalog.calls)


def test_partial_visibility_empty_scope_and_definition_opt_in(monkeypatch):
    # Inaccessible schemas cannot establish absence, while accessible sibling schemas still complete.
    connector, catalog = adapter(
        monkeypatch, connection_options_json={"schemas": ["Sales Ops", "second"]}
    )
    catalog.forbidden = True
    batches = list(connector.discover(DiscoveryScope()))
    assert any(e.status == "forbidden" for b in batches for e in b.enumerations)
    assert any(
        e.status == "complete"
        and e.container_identity
        and e.container_identity.endswith("/second")
        for b in batches
        for e in b.enumerations
    )
    assert not any(q == queries.DEFINITION for q, _ in catalog.calls)
    assert not any(
        q == queries.RELATIONS and p["schema_id"] == 1 for q, p in catalog.calls
    )
    assert not any(
        a.asset_type_code in {"table", "view"}
        for b in connector.discover(DiscoveryScope(schemas=()))
        for a in b.assets
    )


def test_exclusions_gate_children_and_requested_relationships(monkeypatch):
    # Scope narrowing happens before child queries and cannot be expanded by a structural reference.
    connector, catalog = adapter(monkeypatch)
    connector.container_filter = lambda asset: (
        not asset.external_qualified_name.endswith("Sales%20Ops")
    )
    batches = list(connector.discover(DiscoveryScope(include_relationships=False)))
    assert not any(b.relationships for b in batches)
    assert not any(
        q == queries.RELATIONS and p["schema_id"] == 1 for q, p in catalog.calls
    )
    assert all(
        "Sales%20Ops/" not in a.external_qualified_name
        for b in batches
        for a in b.assets
    )


def test_disappearance_and_unstable_listing_never_certify_schema(monkeypatch):
    # Concurrent DDL cannot turn a partial detail fetch into evidence that unrelated assets vanished.
    for flag in ("disappeared", "changed"):
        connector, catalog = adapter(monkeypatch)
        setattr(catalog, flag, True)
        batches = list(connector.discover(DiscoveryScope()))
        assert any(b.warnings for b in batches)
        assert any(
            e.status == "incomplete"
            and e.container_identity
            and e.container_identity.endswith("Sales%20Ops")
            for b in batches
            for e in b.enumerations
        )


def test_identities_rename_replacement_and_safe_missing_boundaries():
    # Object creation time distinguishes replacements; names never prove continuity of governance.
    policy = SQLServerSyncPolicy("ms_test", DiscoveryScope(), {})
    assert external_id("db", "relation", 1, "old") == external_id(
        "db", "relation", 1, "old"
    )
    assert external_id("db", "relation", 1, "old") != external_id(
        "db", "relation", 1, "new"
    )
    assert (
        qualified_name("ms_test", "DB", "a.b", "TABLE / #%")
        == "mssql://ms_test/DB/a.b/TABLE%20%2F%20%23%25"
    )
    assert policy.scope_root(qualified_name("ms_test", "DB", "a")) == "DB"
    with pytest.raises(ConnectorDiscoveryError):
        policy.scope_root("mssql://other/DB/a")
    assert not policy.includes_missing(
        "table", "mssql://ms_test/DB/sys/a", {"connector_type": "sql_server"}, {"DB"}
    )
    assert not policy.includes_missing(
        "table", "mssql://ms_test/DB/a/t", {"connector_type": "mysql"}, {"DB"}
    )


@pytest.mark.parametrize(
    "state,message,code",
    [
        ("28000", "18456 secret-user", "authentication_failed"),
        ("42000", "Cannot open database 4060 secret", "database_not_found"),
        ("08001", "SSL Provider certificate secret", "certificate_validation_failed"),
        ("IM002", "Driver missing secret", "driver_unavailable"),
        ("42000", "Permission denied (229) secret", "permission_denied"),
        ("HYT00", "Timeout secret", "connection_unavailable"),
    ],
)
def test_error_classification_never_returns_driver_messages(state, message, code):
    # Operational diagnostics select fixed help text rather than echoing names, SQL or credentials.
    error = source_error(pyodbc.Error(state, message))
    assert error.error_code == code and "secret" not in str(error)


def test_cancellation_never_certifies_unseen_assets(monkeypatch):
    # The worker must retain earlier metadata if the user cancels a metadata enumeration.
    connector, _ = adapter(monkeypatch)
    connector.cancelled = lambda: True
    with pytest.raises(ConnectorCancelledError):
        list(connector.discover(DiscoveryScope()))


def test_driver_deadlines_are_applied_before_metadata_queries(monkeypatch):
    # Login and query deadlines use separate pyodbc mechanisms, including dialect initialization.
    connector = SQLServerMetadataConnector(
        configuration(
            connection_options_json={"connect_timeout": 3, "query_timeout": 7}
        ),
        SecretStr("synthetic"),
        source_system_code="ms_test",
    )
    captured = {}

    class DriverConnection:
        timeout = 0

    connection = DriverConnection()

    def connect(dsn, **kwargs):
        # Inspect only synthetic connection values within this isolated driver test.
        captured["login"] = kwargs["timeout"]
        return connection

    def engine(url, **kwargs):
        # Creating an engine must not bypass the selected query deadline.
        assert kwargs["hide_parameters"] and kwargs["creator"]() is connection
        return object()

    monkeypatch.setattr(pyodbc, "drivers", lambda: ["ODBC Driver 18 for SQL Server"])
    monkeypatch.setattr(pyodbc, "connect", connect)
    monkeypatch.setattr("app.connectors.sql_server.connector.create_engine", engine)
    connector._engine()
    assert captured["login"] == 3 and connection.timeout == 7
