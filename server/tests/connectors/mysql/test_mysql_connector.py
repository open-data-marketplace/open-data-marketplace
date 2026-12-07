import traceback
from datetime import datetime
from decimal import Decimal
from unittest.mock import patch

import pytest
from mysql.connector import Error as MySQLError
from pydantic import JsonValue, SecretStr
from sqlalchemy import URL
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import NullPool

from app.connectors import create_default_registry
from app.connectors.errors import (
    ConnectorAuthenticationError,
    ConnectorConfigurationError,
    ConnectorConnectionError,
    ConnectorDiscoveryError,
    ConnectorPermissionError,
)
from app.connectors.models import DiscoveredAsset, DiscoveryScope
from app.connectors.mysql import MySQLMetadataConnector
from app.connectors.mysql.mapping import (
    MySQLSyncPolicy,
    column_asset,
    database_asset,
    index_metadata,
    key_metadata,
    qualified_name,
    safe_value,
    table_asset,
)
from app.source_systems.schemas import SourceSystemConnectionRead
from tests.json_assertions import (
    json_bool,
    json_list,
    json_number,
    json_object,
    json_string,
)

PASSWORD = SecretStr("synthetic-connector-password")


def test_mysql_policy_owns_identity_and_exact_scoped_missing_rules() -> None:
    scope = DiscoveryScope(databases=("sales",), include_views=False)
    policy = MySQLSyncPolicy("source", scope, {})
    name = qualified_name("source", "sales", "a/b", "id")
    item = DiscoveredAsset(
        asset_type_code="column", name="id", external_qualified_name=name
    )
    database, identity = policy.identity(item)
    assert database == "sales" and len(identity) == 64
    assert policy.container(item) == qualified_name("source", "sales", "a/b")
    assert policy.roots({"sales"}) == ["mysql://source/sales"]
    owner: dict[str, JsonValue] = {
        "connector_type": "mysql",
        "database": "sales",
        "container_type": "table",
    }
    assert policy.includes_missing("column", name, owner, {"sales"})
    assert not policy.includes_missing(
        "column", name, {**owner, "container_type": "view"}, {"sales"}
    )
    assert not policy.includes_missing(
        "column", name, {**owner, "database": "other"}, {"sales"}
    )


@pytest.mark.parametrize(
    "name",
    [
        "mysql://source/other/t/id",
        "mysql://other/sales/t/id",
        "mysql://source/sales/t",
        "mysql://source/sales/t/%69d",
    ],
)
def test_mysql_policy_rejects_out_of_scope_or_noncanonical_identities(name) -> None:
    policy = MySQLSyncPolicy("source", DiscoveryScope(databases=("sales",)), {})
    item = DiscoveredAsset(
        asset_type_code="column", name="id", external_qualified_name=name
    )
    with pytest.raises(ConnectorDiscoveryError):
        policy.identity(item)


def configuration(**overrides) -> SourceSystemConnectionRead:
    return SourceSystemConnectionRead.model_validate(
        {
            "id": 1,
            "source_system_id": 2,
            "connector_type": "mysql",
            "host": "mysql.example",
            "port": 3306,
            "database_name": "sales",
            "username": "metadata_reader",
            "credentials_configured": True,
            "connection_options_json": None,
            "ssl_mode": "disabled",
            "is_enabled": True,
            "credential_version": 1,
            "last_connection_test_at": None,
            "last_connection_test_status": None,
            "last_connection_test_message": None,
            "created_at": datetime.fromisoformat("2026-10-15T00:00:00"),
            "updated_at": datetime.fromisoformat("2026-10-15T00:00:00"),
            **overrides,
        }
    )


def table_row(**overrides) -> dict:
    return {
        "table_name": "orders",
        "table_type": "BASE TABLE",
        "engine": "InnoDB",
        "table_rows": 123,
        "table_collation": "utf8mb4_0900_ai_ci",
        "create_options": "",
        "data_length": 16384,
        "index_length": 16384,
        "table_comment": "Source table comment",
        **overrides,
    }


def column_row(**overrides) -> dict:
    return {
        "table_name": "orders",
        "column_name": "amount",
        "data_type": "decimal",
        "column_type": "decimal(12,3) unsigned",
        "is_nullable": "NO",
        "numeric_precision": 12,
        "numeric_scale": 3,
        "ordinal_position": 2,
        "character_maximum_length": None,
        "character_octet_length": None,
        "datetime_precision": None,
        "character_set_name": None,
        "collation_name": None,
        "column_default": Decimal("0.125"),
        "extra": "",
        "generation_expression": "",
        "column_key": "",
        "column_comment": "Amount in source currency",
        **overrides,
    }


def test_database_names_are_collision_safe_and_deterministic() -> None:
    assert (
        qualified_name("source", "db", "orders", "id") == "mysql://source/db/orders/id"
    )
    assert qualified_name("source", "a/b", "c") != qualified_name("source", "a", "b/c")
    assert qualified_name("source", "a%2Fb") != qualified_name("source", "a/b")
    assert qualified_name("source", "a b", "odd?#") == "mysql://source/a%20b/odd%3F%23"
    row = {
        "schema_name": "sales",
        "default_character_set_name": "utf8mb4",
        "default_collation_name": "utf8mb4_0900_ai_ci",
    }
    first = database_asset("source", row)
    assert first == database_asset("source", row)
    assert first.asset_type_code == "database"
    assert first.external_qualified_name == "mysql://source/sales"
    assert (
        first.external_id
        != database_asset("source", {**row, "schema_name": "Sales"}).external_id
    )


def test_table_view_and_column_mapping_preserves_native_metadata() -> None:
    table = table_asset(
        "source",
        "sales",
        table_row(),
        password=PASSWORD,
        keys={
            "primary_key": {"name": "PRIMARY", "columns": ["id"]},
            "foreign_keys": [],
        },
        indexes=[],
        include_relationships=True,
    )
    assert table.attributes == {"table_type": "BASE TABLE", "row_count": 123}
    assert table.description is None
    table_metadata = json_object(table.metadata_json)
    assert json_string(table_metadata["table_comment"]) == "Source table comment"
    assert json_bool(table_metadata["row_count_is_estimated"])
    assert json_string(table_metadata["engine"]) == "InnoDB"
    assert json_number(table_metadata["estimated_data_length"]) == 16384
    assert table.parent_external_qualified_name == "mysql://source/sales"
    assert (
        "row_count"
        not in table_asset(
            "source",
            "sales",
            table_row(table_rows=None),
            password=PASSWORD,
            keys={},
            indexes=None,
            include_relationships=False,
        ).attributes
    )
    view = table_asset(
        "source",
        "sales",
        table_row(
            table_type="VIEW",
            is_updatable="YES",
            security_type="DEFINER",
            check_option="NONE",
        ),
        password=PASSWORD,
        keys={},
        indexes=[],
        include_relationships=False,
    )
    assert view.asset_type_code == "view"
    assert view.attributes == {"view_type": "standard"}
    view_metadata = json_object(view.metadata_json)
    assert "view_definition" not in view_metadata
    assert "engine" not in view_metadata
    assert view.parent_external_qualified_name is None
    column = column_asset(
        "source", "sales", column_row(), password=PASSWORD, include_relationships=True
    )
    assert column.attributes == {
        "data_type": "decimal",
        "native_type": "decimal(12,3) unsigned",
        "nullable": False,
        "precision": 12,
        "scale": 3,
    }
    column_metadata = json_object(column.metadata_json)
    assert json_string(column_metadata["column_default"]) == "0.125"
    assert json_string(column_metadata["column_comment"]) == "Amount in source currency"
    assert column.parent_external_qualified_name == table.external_qualified_name
    nullable = column_asset(
        "source",
        "sales",
        column_row(is_nullable="YES", numeric_precision=None, numeric_scale=None),
        password=PASSWORD,
        include_relationships=True,
    )
    assert nullable.attributes["nullable"]
    assert "precision" not in nullable.attributes


def test_composite_keys_foreign_key_order_and_index_expressions() -> None:
    common = {
        "table_schema": "sales",
        "table_name": "orders",
    }
    # Action rules come from a separate bounded dictionary read, not the key-column rows.
    rules = [
        {
            "table_name": "orders",
            "constraint_name": "fk_customer",
            "update_rule": "CASCADE",
            "delete_rule": "RESTRICT",
        }
    ]
    rows = [
        {
            **common,
            "constraint_name": "PRIMARY",
            "constraint_type": "PRIMARY KEY",
            "column_name": column,
            "ordinal_position": position,
        }
        for position, column in enumerate(("tenant_id", "id"), 1)
    ] + [
        {
            **common,
            "constraint_name": "fk_customer",
            "constraint_type": "FOREIGN KEY",
            "column_name": column,
            "referenced_table_schema": "sales",
            "referenced_table_name": "customer",
            "referenced_column_name": target,
            "ordinal_position": position,
        }
        for position, (column, target) in enumerate(
            (("tenant_id", "tenant_id"), ("customer_id", "id")), 1
        )
    ]
    metadata = json_object(
        key_metadata("source", rows, PASSWORD, referential_constraints=rules)["orders"]
    )
    primary_key = json_object(metadata["primary_key"])
    assert tuple(json_string(value) for value in json_list(primary_key["columns"])) == (
        "tenant_id",
        "id",
    )
    fk = json_object(json_list(metadata["foreign_keys"])[0])
    assert tuple(json_string(value) for value in json_list(fk["columns"])) == (
        "tenant_id",
        "customer_id",
    )
    assert tuple(
        json_string(value) for value in json_list(fk["referenced_columns"])
    ) == ("tenant_id", "id")
    mapping = json_object(json_list(fk["column_mappings"])[1])
    assert json_string(mapping["target_external_qualified_name"]) == (
        "mysql://source/sales/customer/id"
    )
    assert json_string(fk["update_rule"]) == "CASCADE"
    indexes = index_metadata(
        [
            {
                "table_name": "orders",
                "index_name": "ix_expr",
                "non_unique": 1,
                "index_type": "BTREE",
                "index_comment": "Index comment",
                "is_visible": "YES",
                "column_name": None,
                "expression": "lower(`label`)",
                "seq_in_index": 1,
                "sub_part": None,
                "collation": "A",
            },
        ],
        PASSWORD,
    )
    index = json_object(json_list(indexes["orders"])[0])
    column = json_object(json_list(index["columns"])[0])
    assert json_string(column["expression"]) == "lower(`label`)"
    assert not json_bool(index["unique"])


def test_serialization_redacts_password_and_credential_urls() -> None:
    value = f"{PASSWORD.get_secret_value()} mysql://reader:other-secret@host/db"
    result = json_string(safe_value(value, PASSWORD))
    assert PASSWORD.get_secret_value() not in result
    assert "other-secret" not in result
    assert safe_value(b"\x00\x01", PASSWORD) == "0001"
    with pytest.raises(ConnectorDiscoveryError):
        safe_value(object(), PASSWORD)


@pytest.mark.parametrize(
    "changes",
    [
        {"is_enabled": False},
        {"connector_type": "sql_server"},
        {"ssl_mode": "unknown"},
        {
            "ssl_mode": "verify_identity",
            "connection_options_json": {"verify_server_certificate": False},
        },
    ],
)
def test_configuration_is_validated_before_source_access(changes) -> None:
    with pytest.raises(ConnectorConfigurationError):
        MySQLMetadataConnector(configuration(**changes), PASSWORD, "source")


@pytest.mark.parametrize("batch_size", [0, 1001, True])
def test_invalid_batch_size_is_rejected(batch_size) -> None:
    with pytest.raises(ConnectorConfigurationError):
        MySQLMetadataConnector(
            configuration(), PASSWORD, "source", batch_size=batch_size
        )


def test_url_and_driver_options_are_explicit_and_engine_is_disposed() -> None:
    connector = MySQLMetadataConnector(
        configuration(
            connection_options_json={
                "connect_timeout": 12,
                "read_timeout": 13,
                "write_timeout": 14,
                "charset": "utf8mb4",
            }
        ),
        PASSWORD,
        "source",
    )
    with patch("app.connectors.mysql.connector.create_engine") as create:
        engine = create.return_value
        connection = engine.connect.return_value.__enter__.return_value
        connection.scalar.side_effect = [1, "8.0.46-sensitive-suffix"]
        result = connector.test_connection()
        args, kwargs = create.call_args
        assert isinstance(args[0], URL)
        assert args[0].drivername == "mysql+mysqlconnector"
        assert args[0].password == PASSWORD.get_secret_value()
        assert args[0].database is None
        assert kwargs["pool_pre_ping"]
        assert kwargs["poolclass"] is NullPool
        assert kwargs["hide_parameters"] and not kwargs["echo"]
        assert kwargs["connect_args"]["connection_timeout"] == 12
        assert kwargs["connect_args"]["read_timeout"] == 13
        assert kwargs["connect_args"]["write_timeout"] == 14
        assert "include_system_databases" not in kwargs["connect_args"]
        assert result.success and result.server_version == "8.0.46"
        assert result.latency_ms is not None and result.latency_ms >= 0
        engine.dispose.assert_called_once()
    assert PASSWORD.get_secret_value() not in repr(connector)


@pytest.mark.parametrize("api_verify_tls", ["true", "false"])
def test_tls_options_are_not_passed_blindly_and_required_tls_cannot_fallback(
    monkeypatch, api_verify_tls
) -> None:
    # The outbound API flag must not change source database certificate or identity checks.
    monkeypatch.setenv("VERIFY_TLS", api_verify_tls)
    connector = MySQLMetadataConnector(
        configuration(
            ssl_mode="verify_identity",
            connection_options_json={"ssl_ca": "/etc/ssl/mysql.pem"},
        ),
        PASSWORD,
        "source",
    )
    with patch("app.connectors.mysql.connector.create_engine") as create:
        connection = create.return_value.connect.return_value.__enter__.return_value
        connection.scalar.side_effect = [1, "8.0.46"]
        connection.execute.return_value.one.return_value = ("Ssl_cipher", "")
        with pytest.raises(ConnectorConfigurationError):
            connector.test_connection()
        options = create.call_args.kwargs["connect_args"]
        assert options["ssl_ca"] == "/etc/ssl/mysql.pem"
        assert options["ssl_verify_cert"] and options["ssl_verify_identity"]
        assert not options["ssl_disabled"]
        create.return_value.dispose.assert_called_once()


@pytest.mark.parametrize(
    ("errno", "expected"),
    [
        (1045, ConnectorAuthenticationError),
        (1044, ConnectorPermissionError),
        (1142, ConnectorPermissionError),
        (2003, ConnectorConnectionError),
        (2013, ConnectorConnectionError),
        (3024, ConnectorConnectionError),
        (1049, ConnectorConfigurationError),
        (2026, ConnectorConfigurationError),
    ],
)
def test_connection_failures_are_sanitized(errno, expected, caplog) -> None:
    connector = MySQLMetadataConnector(configuration(), PASSWORD, "source")
    raw = MySQLError(
        msg=f"mysql://reader:{PASSWORD.get_secret_value()}@private-host", errno=errno
    )
    with patch("app.connectors.mysql.connector.create_engine") as create:
        create.return_value.connect.side_effect = OperationalError(
            "private sql", {}, raw
        )
        with pytest.raises(expected) as error:
            connector.test_connection()
        message = "".join(traceback.format_exception(error.value))
        assert PASSWORD.get_secret_value() not in message
        assert "private-host" not in message
        assert "private sql" not in message
        assert PASSWORD.get_secret_value() not in caplog.text
        create.return_value.dispose.assert_called_once()


def test_discovery_failure_never_emits_completion_and_disposes_engine() -> None:
    connector = MySQLMetadataConnector(configuration(), PASSWORD, "source")
    with patch("app.connectors.mysql.connector.create_engine") as create:
        connection = create.return_value.connect.return_value.__enter__.return_value
        connection.scalar.return_value = "8.0.46"
        connection.execute.side_effect = OperationalError(
            "private sql", {}, MySQLError(msg=PASSWORD.get_secret_value(), errno=1142)
        )
        with pytest.raises(ConnectorPermissionError):
            list(connector.discover(DiscoveryScope()))
        create.return_value.dispose.assert_called_once()


@pytest.mark.parametrize("failure", [TimeoutError(), OSError(), ValueError()])
def test_python_connection_errors_are_sanitized_and_dispose_engine(failure) -> None:
    connector = MySQLMetadataConnector(configuration(), PASSWORD, "source")
    expected = (
        ConnectorConfigurationError
        if isinstance(failure, ValueError)
        else ConnectorConnectionError
    )
    with patch("app.connectors.mysql.connector.create_engine") as create:
        create.return_value.connect.side_effect = failure
        with pytest.raises(expected):
            connector.test_connection()
        create.return_value.dispose.assert_called_once()


def test_engine_creation_failure_is_sanitized() -> None:
    connector = MySQLMetadataConnector(configuration(), PASSWORD, "source")
    with (
        patch(
            "app.connectors.mysql.connector.create_engine",
            side_effect=ValueError(PASSWORD.get_secret_value()),
        ),
        pytest.raises(ConnectorConfigurationError) as error,
    ):
        connector.test_connection()
    assert PASSWORD.get_secret_value() not in "".join(
        traceback.format_exception(error.value)
    )


def test_default_timeout_and_tls_are_explicit_and_scan_flags_never_reach_driver() -> (
    None
):
    connector = MySQLMetadataConnector(
        configuration(
            ssl_mode=None,
            connection_options_json={
                "include_system_databases": True,
                "include_view_definitions": True,
            },
        ),
        PASSWORD,
        "source",
    )
    with patch("app.connectors.mysql.connector.create_engine") as create:
        connector._engine()
        options = create.call_args.kwargs["connect_args"]
        assert options["connection_timeout"] == 10
        assert options["read_timeout"] == options["write_timeout"] == 30
        assert options["ssl_verify_cert"] and options["ssl_verify_identity"]
        assert not options["ssl_disabled"] and not options["allow_local_infile"]
        assert "include_view_definitions" not in options
        assert "include_system_databases" not in options


@pytest.mark.parametrize(
    "version", ["5.7.44", "10.11.0-MariaDB", "untrusted-host-message"]
)
def test_unsupported_server_is_rejected_without_reflecting_version(version) -> None:
    connector = MySQLMetadataConnector(configuration(), PASSWORD, "source")
    with patch("app.connectors.mysql.connector.create_engine") as create:
        connection = create.return_value.connect.return_value.__enter__.return_value
        connection.scalar.side_effect = [1, version]
        with pytest.raises(ConnectorConfigurationError) as error:
            connector.test_connection()
        assert version not in str(error.value)
        create.return_value.dispose.assert_called_once()


@pytest.mark.usefixtures("connector_registry_drivers")
def test_cancellation_before_connect_is_incomplete_and_registry_uses_framework() -> (
    None
):
    connector = create_default_registry().create(
        "mysql",
        configuration=configuration(),
        password=PASSWORD,
        source_system_code="source",
        is_cancelled=lambda: True,
    )
    with patch("app.connectors.mysql.connector.create_engine") as create:
        batches = list(connector.discover(DiscoveryScope()))
        assert len(batches) == 1 and not batches[0].is_complete
        assert batches[0].warnings == ("Discovery cancelled",)
        create.assert_not_called()


def test_mysql_connector_capabilities_do_not_invent_separate_schemas() -> None:
    connector = MySQLMetadataConnector(configuration(), PASSWORD, "source")
    assert not connector.capabilities.supports_schemas
    assert not connector.capabilities.supports_catalogs
    assert connector.capabilities.supports_foreign_keys
    assert not connector.capabilities.supports_incremental_scan


def test_default_scope_filters_system_databases_without_requiring_system_privileges() -> (
    None
):
    rows = [
        {
            "schema_name": database,
            "default_character_set_name": "utf8mb4",
            "default_collation_name": "utf8mb4_0900_ai_ci",
        }
        for database in (
            "information_schema",
            "mysql",
            "performance_schema",
            "sales",
            "sys",
        )
    ]
    connector = MySQLMetadataConnector(
        configuration(database_name=None), PASSWORD, "source"
    )
    with patch("app.connectors.mysql.connector.create_engine") as create:
        connection = create.return_value.connect.return_value.__enter__.return_value
        connection.scalar.return_value = "8.0.46"
        connection.execute.return_value.mappings.return_value = rows
        batches = list(
            connector.discover(
                DiscoveryScope(include_tables=False, include_views=False)
            )
        )
        assert [asset.name for batch in batches for asset in batch.assets] == ["sales"]
        assert batches[-1].is_complete
        create.return_value.dispose.assert_called_once()
