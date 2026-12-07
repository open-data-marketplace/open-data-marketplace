"""Controlled Oracle dictionary contracts; local demo objects are never modified."""

from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

pytest.importorskip(
    "oracledb",
    reason="Oracle connector tests require the oracledb driver",
    exc_type=ModuleNotFoundError,
)

import oracledb
from pydantic import SecretStr, ValidationError

from app.connectors import DiscoveryScope, create_default_registry
from app.connectors.errors import ConnectorCancelledError
from app.connectors.oracle import queries
from app.connectors.oracle.configuration import OracleConnectionOptions
from app.connectors.oracle.connector import (
    OracleMetadataConnector,
    OracleUnsupportedError,
    native_type,
    source_error,
)
from app.connectors.oracle.mapping import OracleSyncPolicy, external_id, qualified_name
from app.source_systems.schemas import SourceSystemConnectionCreate
from tests.connectors.sql_server.test_sql_server_connector import (
    configuration as sql_configuration,
)
from tests.connectors.sql_server.test_sql_server_connector import (
    object_list,
    object_value,
)


def configuration(**changes):
    # Real environment credentials are excluded from all controlled fixtures.
    values = dict(
        connector_type="oracle",
        port=1521,
        database_name="FREEPDB1",
        connection_options_json={
            "schemas": ["CUSTOMER", "Mixed Owner"],
            "include_view_definitions": True,
        },
    )
    return sql_configuration(**{**values, **changes})


class Catalog:
    def __init__(self):
        # Dictionary aliases use lowercase keys without normalizing Oracle identifier values.
        self.calls = []
        self.optional_denied = False
        self.missing_detail = False
        self.restrict_owner = False

    def rows(self, connection, query, params):
        # Only catalog I/O is controlled; normalization, scope and relationship mapping use the real adapter.
        self.calls.append((query, dict(params)))
        if query == queries.CONTEXT:
            return iter(
                [
                    dict(
                        database_name="FREEPDB1",
                        pdb_name="FREEPDB1",
                        reported_service="freepdb1",
                    )
                ]
            )
        if query == queries.OWNERS:
            return iter(
                [
                    dict(name=n, oid=i, creation="2026-01-01")
                    for n, i in [("CUSTOMER", 1), ("Mixed Owner", 2)]
                ]
            )
        if (
            self.restrict_owner
            and params.get("owner") == "CUSTOMER"
            and query == queries.RELATIONS
        ):
            raise oracledb.DatabaseError(
                SimpleNamespace(code=1031, full_code="ORA-01031")
            )
        if query == queries.RELATIONS:
            return iter(
                [
                    dict(
                        name=n,
                        oid=i,
                        creation="2026-01-01",
                        kind=k,
                        description="Source comment",
                    )
                    for n, i, k in (
                        [
                            ("CUSTOMERS", 10, "TABLE"),
                            ("View", 11, "VIEW"),
                            ("Snapshot", 12, "MATERIALIZED VIEW"),
                        ]
                        if params["owner"] == "CUSTOMER"
                        else [("CUSTOMERS", 20, "TABLE")]
                    )
                ]
            )
        if query == queries.COLUMNS:
            return iter(
                []
                if self.missing_detail
                and params["name"] == "CUSTOMERS"
                and params["owner"] == "CUSTOMER"
                else [
                    dict(
                        name=n,
                        position=i,
                        internal_id=i + 10,
                        data_type=t,
                        data_type_owner=None,
                        data_length=40,
                        data_precision=12 if i == 2 else None,
                        data_scale=2 if i == 2 else None,
                        char_length=20,
                        char_used="C",
                        nullable="N" if i == 1 else "Y",
                        data_default="1" if i == 1 else None,
                        identity_column="YES" if i == 1 else "NO",
                        virtual_column="YES" if i == 2 else "NO",
                        default_on_null="NO",
                        description="Column comment" if i == 1 else None,
                    )
                    for n, i, t in [("ID /#", 1, "VARCHAR2"), ("Amount", 2, "NUMBER")]
                ]
            )
        if query == queries.CURRENT:
            return iter(
                [
                    dict(
                        name=params["name"],
                        oid=10
                        if params["owner"] == "CUSTOMER"
                        and params["name"] == "CUSTOMERS"
                        else 20
                        if params["owner"] != "CUSTOMER"
                        else 11
                        if params["name"] == "View"
                        else 12,
                        creation="2026-01-01",
                    )
                ]
            )
        if query == queries.IDENTITIES:
            if self.optional_denied:
                raise oracledb.DatabaseError(
                    SimpleNamespace(code=942, full_code="ORA-00942")
                )
            return iter(
                [
                    dict(
                        column_name="ID /#",
                        generation_type="ALWAYS",
                        identity_options="START WITH: 1, INCREMENT BY: 1",
                    )
                ]
            )
        if query == queries.CONSTRAINTS:
            rows = [
                dict(
                    owner=params["owner"],
                    constraint_name="PK",
                    constraint_type="P",
                    status="ENABLED",
                    validated="VALIDATED",
                    deferrable="NOT DEFERRABLE",
                    deferred="IMMEDIATE",
                    delete_rule=None,
                    column_name=n,
                    position=i,
                    target_owner=None,
                    target_table=None,
                    target_column=None,
                )
                for n, i in [("ID /#", 1), ("Amount", 2)]
            ]
            if params["owner"] == "CUSTOMER" and params["name"] == "CUSTOMERS":
                rows += [
                    dict(
                        owner="CUSTOMER",
                        constraint_name="FK",
                        constraint_type="R",
                        status="ENABLED",
                        validated="VALIDATED",
                        deferrable="NOT DEFERRABLE",
                        deferred="IMMEDIATE",
                        delete_rule="NO ACTION",
                        column_name=n,
                        position=i,
                        target_owner="Mixed Owner",
                        target_table="CUSTOMERS",
                        target_column=n,
                    )
                    for n, i in [("ID /#", 1), ("Amount", 2)]
                ]
            return iter(rows)
        if query == queries.INDEXES:
            return iter(
                [
                    dict(
                        owner=params["owner"],
                        index_name="IX",
                        index_type="NORMAL",
                        uniqueness="UNIQUE",
                        status="VALID",
                        column_name=n,
                        column_position=i,
                        descend="ASC",
                    )
                    for n, i in [("ID /#", 1), ("Amount", 2)]
                ]
            )
        if query in {queries.VIEW_DEFINITION, queries.MVIEW_DEFINITION}:
            return iter([dict(definition="SELECT id FROM CUSTOMER.CUSTOMERS")])
        raise AssertionError(query)


def adapter(monkeypatch, **changes):
    # Thin connection management is independently tested; mapping uses a provider-neutral stream contract.
    connector = OracleMetadataConnector(
        configuration(**changes),
        SecretStr("synthetic"),
        source_system_code="oracle_test",
        batch_size=1,
    )
    catalog = Catalog()
    monkeypatch.setattr(connector, "_connect", lambda: nullcontext(object()))
    monkeypatch.setattr(connector, "_rows", catalog.rows)
    return connector, catalog


@pytest.mark.usefixtures("connector_registry_drivers")
def test_validation_registry_defaults_and_descriptor_safety():
    # A service is required, and Oracle address fields cannot smuggle SID or TNS descriptor entries.
    base = dict(
        connector_type="oracle",
        host="localhost",
        port=1521,
        database_name="FREEPDB1",
        username="reader",
        password=SecretStr("synthetic"),
    )
    data = SourceSystemConnectionCreate.model_validate(
        {**base, "connection_options_json": {"call_timeout": 2000}}
    )
    assert isinstance(data.connection_options_json, OracleConnectionOptions)
    assert data.connection_options_json.call_timeout == 2000
    assert "synthetic" not in data.model_dump_json()
    for change in (
        {"database_name": None},
        {"database_name": "FREEPDB1)(SID=other)"},
        {"host": "db)(SERVICE_NAME=other)"},
        {"ssl_mode": "required"},
        {"connection_options_json": {"mode": "SYSDBA"}},
        {"connection_options_json": {"schemas": ["A", "A"]}},
        {"connection_options_json": {"call_timeout": True}},
    ):
        with pytest.raises(ValidationError):
            SourceSystemConnectionCreate.model_validate({**base, **change})
    registry = create_default_registry()
    profile = registry.configuration("oracle")
    assert (
        profile is not None
        and profile.database_label == "Service name"
        and profile.default_port == 1521
    )
    assert registry.create(
        "oracle",
        configuration=configuration(),
        password=SecretStr("synthetic"),
        source_system_code="oracle_test",
    ).capabilities.supports_views


def test_thin_service_parameters_password_characters_and_timeouts(monkeypatch):
    # Authentication remains separate from driver address construction; no SID, Thick client or admin mode is used.
    connector = OracleMetadataConnector(
        configuration(), SecretStr("p@ss;)(/# word"), source_system_code="oracle_test"
    )
    calls = {}
    connection = SimpleNamespace(call_timeout=0)

    def connect(**kwargs):
        # Capture synthetic values only to verify the driver boundary.
        calls.update(kwargs)
        return connection

    monkeypatch.setattr(oracledb, "connect", connect)
    monkeypatch.setattr(oracledb, "is_thin_mode", lambda: True)
    assert connector._connect() is connection
    assert (
        calls["password"] == "p@ss;)(/# word"
        and calls["mode"] == oracledb.AUTH_MODE_DEFAULT
    )
    params = calls["params"]
    assert (
        params.service_name == "FREEPDB1"
        and params.sid is None
        and params.tcp_connect_timeout == 10
    )
    assert "p@ss" not in params.get_connect_string()
    assert connection.call_timeout == 30000
    monkeypatch.setattr(oracledb, "is_thin_mode", lambda: False)
    with pytest.raises(OracleUnsupportedError):
        connector._connect()


def test_production_oracle_requires_verified_tcps(monkeypatch):
    # A production Source System can connect only through the verified TLS listener.
    from app.connectors.egress import SourceTransportDenied

    monkeypatch.setenv("ENV", "PRODUCTION")
    monkeypatch.setenv("SOURCE_EGRESS_ALLOWLIST", '["host:1521"]')
    plaintext = configuration(host="host")
    with pytest.raises(SourceTransportDenied):
        OracleMetadataConnector(
            plaintext, SecretStr("fixture"), source_system_code="oracle"
        )

    secure = configuration(host="host", connection_options_json={"tls": True})
    connector = OracleMetadataConnector(
        secure, SecretStr("fixture"), source_system_code="oracle"
    )
    connect = Mock(return_value=SimpleNamespace(call_timeout=0))
    monkeypatch.setattr(oracledb, "connect", connect)
    connector._connect()
    params = connect.call_args.kwargs["params"]
    assert params.protocol == "tcps"
    assert params.ssl_server_dn_match is True


@pytest.mark.parametrize(
    "name,precision,scale,used,length,expected",
    [
        ("NUMBER", None, None, None, 22, "NUMBER"),
        ("NUMBER", None, 0, None, 22, "NUMBER(*,0)"),
        ("NUMBER", 12, 2, None, 22, "NUMBER(12,2)"),
        ("NUMBER", 8, -2, None, 22, "NUMBER(8,-2)"),
        ("VARCHAR2", None, None, "C", 40, "VARCHAR2(20 CHAR)"),
        ("VARCHAR2", None, None, "B", 40, "VARCHAR2(40 BYTE)"),
        ("NVARCHAR2", None, None, "C", 40, "NVARCHAR2(20)"),
        ("RAW", None, None, None, 16, "RAW(16)"),
        ("DATE", None, None, None, 7, "DATE"),
        (
            "TIMESTAMP(6) WITH LOCAL TIME ZONE",
            None,
            6,
            None,
            11,
            "TIMESTAMP(6) WITH LOCAL TIME ZONE",
        ),
        ("CLOB", None, None, None, 4000, "CLOB"),
        ("BLOB", None, None, None, 4000, "BLOB"),
    ],
)
def test_native_types_preserve_oracle_semantics(
    name, precision, scale, used, length, expected
):
    # Byte/character semantics and unspecified NUMBER metadata must not become invented lengths or precision.
    assert (
        native_type(
            dict(
                data_type=name,
                data_precision=precision,
                data_scale=scale,
                char_used=used,
                data_length=length,
                char_length=20,
            )
        )
        == expected
    )


def test_mixed_objects_case_columns_comments_composite_keys_and_scope(monkeypatch):
    # Tables, views and materialized views use the established hierarchy with direct structural references only.
    connector, catalog = adapter(monkeypatch)
    batches = list(connector.discover(DiscoveryScope()))
    assets = [a for batch in batches for a in batch.assets]
    assert len(assets) == 15 and len({a.external_id for a in assets}) == 15
    assert len({a.external_qualified_name for a in assets}) == 15
    table = next(
        a for a in assets if a.asset_type_code == "table" and a.name == "CUSTOMERS"
    )
    assert table.metadata_json is not None
    pk = object_value(table.metadata_json["primary_key"])
    assert pk["columns"] == ["ID /#", "Amount"]
    edge = next(
        r
        for batch in batches
        for r in batch.relationships
        if r.relationship_type_code == "foreign_key"
    )
    assert edge.source_external_qualified_name.endswith(
        "/CUSTOMER/CUSTOMERS"
    ) and edge.target_external_qualified_name.endswith("/Mixed%20Owner/CUSTOMERS")
    assert edge.metadata_json is not None
    mappings = object_list(
        object_list(edge.metadata_json["foreign_keys"])[0]["column_mappings"]
    )
    assert [m["ordinal_position"] for m in mappings] == [1, 2]
    assert any(a.attributes.get("view_type") == "materialized" for a in assets)
    assert any(
        a.name == "Amount" and "description" not in a.model_fields_set for a in assets
    )
    assert all(
        e.asset_type_codes == ("column",)
        for batch in batches
        for e in batch.enumerations
        if e.status == "complete"
    )
    assert not any(
        r.relationship_type_code == "data_flow"
        for batch in batches
        for r in batch.relationships
    )
    assert not any(batch.warnings for batch in batches)
    assert (
        "NOT EXISTS" in queries.RELATIONS and "oracle_maintained='N'" in queries.OWNERS
    )
    assert all("Mixed Owner" not in query for query, _ in catalog.calls)


def test_exclusions_and_owner_filters_do_not_probe_children(monkeypatch):
    # Parent exclusion is checked before any granted-object lookup, even without an explicit owner filter.
    connector, catalog = adapter(monkeypatch, connection_options_json={})
    connector.container_filter = lambda a: (
        not a.external_qualified_name.endswith("/CUSTOMER")
    )
    batches = list(connector.discover(DiscoveryScope(include_relationships=False)))
    assert not any(
        q == queries.RELATIONS and p["owner"] == "CUSTOMER" for q, p in catalog.calls
    )
    assert not any(batch.relationships for batch in batches)
    connector, catalog = adapter(monkeypatch)
    selected = list(connector.discover(DiscoveryScope(schemas=("CUSTOMER",))))
    assert not any(
        r.relationship_type_code == "foreign_key"
        for b in selected
        for r in b.relationships
    )
    assert not any(
        q == queries.RELATIONS and p["owner"] == "Mixed Owner" for q, p in catalog.calls
    )


def test_optional_permissions_and_hidden_objects_never_imply_deletion(monkeypatch):
    # Optional dictionary restrictions keep relation import; invisible objects cannot certify missing assets.
    connector, catalog = adapter(monkeypatch)
    catalog.optional_denied = True
    batches = list(connector.discover(DiscoveryScope()))
    assert any(b.warnings for b in batches) and any(
        a.asset_type_code == "table" for b in batches for a in b.assets
    )
    policy = OracleSyncPolicy("oracle_test", DiscoveryScope(), {})
    assert not policy.includes_missing(
        "table",
        "oracle://oracle_test/FREEPDB1/CUSTOMER/T",
        {"connector_type": "oracle"},
        {"FREEPDB1"},
    )
    assert policy.includes_missing(
        "column",
        "oracle://oracle_test/FREEPDB1/CUSTOMER/T/C",
        {"connector_type": "oracle", "container_type": "table"},
        {"FREEPDB1"},
    )
    catalog.optional_denied = False
    catalog.missing_detail = True
    batches = list(connector.discover(DiscoveryScope()))
    assert any("relation_metadata_unavailable" in b.warnings for b in batches)
    assert not any(
        e.status == "complete"
        and e.container_identity == "oracle://oracle_test/FREEPDB1/CUSTOMER/CUSTOMERS"
        for b in batches
        for e in b.enumerations
    )


def test_permission_failure_keeps_accessible_sibling_owners(monkeypatch):
    # A denied owner never proves absence and does not discard metadata from another owner.
    connector, catalog = adapter(monkeypatch)
    catalog.restrict_owner = True
    batches = list(connector.discover(DiscoveryScope()))
    assert any(e.status == "forbidden" for b in batches for e in b.enumerations)
    assert any(
        a.external_qualified_name.endswith("/Mixed%20Owner/CUSTOMERS")
        for b in batches
        for a in b.assets
    )


def test_definition_opt_in_and_cancellation(monkeypatch):
    # Disabling collection skips LONG definition reads, while cancellation never emits broad completeness.
    connector, catalog = adapter(
        monkeypatch, connection_options_json={"schemas": ["CUSTOMER"]}
    )
    list(connector.discover(DiscoveryScope()))
    assert not any(
        q in {queries.VIEW_DEFINITION, queries.MVIEW_DEFINITION}
        for q, _ in catalog.calls
    )
    connector.cancelled = lambda: True
    with pytest.raises(ConnectorCancelledError):
        list(connector.discover(DiscoveryScope()))


def test_stable_object_generations_and_lob_handling(monkeypatch):
    # Names are mutable locators; dictionary LOB values are materialized without leaking an active secret.
    connector, _ = adapter(monkeypatch)
    old = connector._asset(
        "table",
        "FREEPDB1",
        {"name": "OLD", "oid": 5, "creation": "2026"},
        "FREEPDB1",
        "CUSTOMER",
    )
    new = connector._asset(
        "view",
        "FREEPDB1",
        {"name": "New View", "oid": 5, "creation": "2026"},
        "FREEPDB1",
        "CUSTOMER",
    )
    assert (
        old.external_id == new.external_id
        and old.external_qualified_name != new.external_qualified_name
    )
    assert external_id("FREEPDB1", "relation", 5, "2026") != external_id(
        "FREEPDB1", "relation", 5, "2027"
    )

    class LOB:
        def read(self):
            # A test dictionary LOB deliberately contains a synthetic secret to verify redaction.
            return "definition synthetic"

    monkeypatch.setattr(oracledb, "LOB", LOB)
    assert connector._clean(LOB()) == "definition [redacted]"
    assert (
        qualified_name("source", "FREEPDB1", "Mixed Owner", "A/B")
        == "oracle://source/FREEPDB1/Mixed%20Owner/A%2FB"
    )


@pytest.mark.parametrize(
    "code,full_code,expected",
    [
        (1017, "ORA-01017", "authentication_failed"),
        (28000, "ORA-28000", "account_locked"),
        (28001, "ORA-28001", "account_expired"),
        (12514, "ORA-12514", "service_unavailable"),
        (0, "DPY-6001", "service_unavailable"),
        (1031, "ORA-01031", "permission_denied"),
        (0, "DPY-3015", "unsupported_authentication"),
        (0, "DPY-6005", "connection_unavailable"),
    ],
)
def test_driver_errors_are_fixed_sanitized_messages(code, full_code, expected):
    # Driver diagnostics may carry passwords or addresses; only fixed codes and safe help text leave the adapter.
    error = oracledb.DatabaseError(
        SimpleNamespace(code=code, full_code=full_code, message="sensitive synthetic")
    )
    safe = source_error(error)
    assert (
        safe.error_code == expected
        and "synthetic" not in str(safe)
        and "sensitive" not in str(safe)
    )


def test_wrapped_thin_listener_error_keeps_its_specific_safe_reason():
    # The live Thin driver wraps an unknown service in DPY-6005; callers still need the actionable listener reason.
    outer = oracledb.OperationalError(SimpleNamespace(code=0, full_code="DPY-6005"))
    outer.__cause__ = oracledb.OperationalError(
        SimpleNamespace(code=0, full_code="DPY-6001")
    )
    assert source_error(outer).error_code == "service_unavailable"
