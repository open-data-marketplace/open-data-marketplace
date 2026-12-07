"""Controlled MariaDB dictionary differences and compatibility regressions."""

from typing import cast
from unittest.mock import patch

import pytest
from mysql.connector import Error as DriverError
from pydantic import SecretStr, ValidationError
from sqlalchemy.engine import Connection

from app.connectors import DiscoveryScope, create_default_registry
from app.connectors.errors import ConnectorConfigurationError
from app.connectors.mariadb import queries
from app.connectors.mariadb.connector import MariaDBMetadataConnector
from app.connectors.mariadb.mapping import MariaDBSyncPolicy
from app.connectors.mysql.mapping import column_asset, key_metadata, table_asset
from app.source_systems.schemas import SourceSystemConnectionCreate
from tests.connectors.mysql.test_mysql_connector import PASSWORD, column_row, table_row
from tests.connectors.mysql.test_mysql_connector import (
    configuration as mysql_configuration,
)
from tests.json_assertions import json_list, json_object


def configuration(**changes):
    # Tests never embed local demo credentials; the reader password is supplied only by opt-in live checks.
    return mysql_configuration(
        connector_type="mariadb", database_name="demo", **changes
    )


@pytest.mark.usefixtures("connector_registry_drivers")
def test_configuration_registration_and_namespace():
    # MariaDB is an explicit supported type while reusing MySQL-compatible, strictly validated options.
    registry = create_default_registry()
    assert "mariadb" in registry.registered_types()
    profile = registry.configuration("mariadb")
    assert (
        profile
        and profile.default_port == 3306
        and profile.flow == "database"
        and profile.database_required
    )
    for values in (
        {"username": "reader"},
        {"database_name": "demo"},
        {
            "database_name": "demo",
            "username": "reader",
            "connection_options_json": {"unknown": True},
        },
    ):
        with pytest.raises(ValidationError):
            SourceSystemConnectionCreate.model_validate(
                {
                    "connector_type": "mariadb",
                    "host": "localhost",
                    "port": 3306,
                    **values,
                }
            )
    policy = MariaDBSyncPolicy("source", DiscoveryScope(databases=("demo",)), {})
    adapter = MariaDBMetadataConnector(configuration(), PASSWORD, "source")
    item = table_asset(
        "source",
        "demo",
        table_row(),
        password=PASSWORD,
        keys={},
        indexes=[],
        include_relationships=True,
        scheme="mariadb",
    )
    assert policy.identity(item)[0] == "demo"
    assert policy.roots({"demo"}) == ["mariadb://source/demo"]
    assert policy.managed_field_ownership and policy.strict_provider_identity
    assert (
        adapter.connector_type == "mariadb"
        and not adapter.capabilities.supports_schemas
    )
    assert policy.includes_missing(
        "table",
        item.external_qualified_name,
        {"connector_type": "mariadb", "database": "demo"},
        {"demo"},
    )
    assert not policy.includes_missing(
        "table",
        item.external_qualified_name,
        {"connector_type": "mysql", "database": "demo"},
        {"demo"},
    )


@pytest.mark.parametrize(
    "native,kind,extra,expression",
    [
        ("bigint(20) unsigned", "bigint", "auto_increment", ""),
        ("enum('a','b')", "enum", "", ""),
        ("set('a','b')", "set", "", ""),
        ("tinyint(1)", "tinyint", "", ""),
        ("longtext", "longtext", "", ""),
        ("decimal(12,2)", "decimal", "STORED GENERATED", "`amount` * 2"),
    ],
)
def test_native_types_comments_defaults_generated_and_identity(
    native, kind, extra, expression
):
    # No type inference turns all TINYINT(1) into booleans or LONGTEXT into native JSON.
    adapter = MariaDBMetadataConnector(configuration(), PASSWORD, "source")
    row = column_row(
        column_name="Mixed /#",
        column_type=native,
        data_type=kind,
        extra=extra,
        generation_expression=expression,
    )
    asset = adapter._normalize_asset(
        column_asset(
            "source",
            "demo",
            row,
            password=PASSWORD,
            include_relationships=True,
            scheme="mariadb",
        )
    )
    assert (
        asset.attributes["native_type"] == native
        and asset.attributes["data_type"] == kind
    )
    assert asset.description == "Amount in source currency"
    assert asset.metadata_json
    assert asset.metadata_json["is_auto_increment"] == ("auto_increment" in extra)
    assert asset.metadata_json["is_generated"] == ("GENERATED" in extra)
    assert asset.metadata_json["generation_expression"] == expression
    assert asset.metadata_json["column_default"] == "0.125"
    assert "%2F%23" in asset.external_qualified_name and asset.external_id
    other = column_asset(
        "source",
        "other",
        row,
        password=PASSWORD,
        include_relationships=True,
        scheme="mariadb",
    )
    assert other.external_id != asset.external_id
    blank = adapter._normalize_asset(
        column_asset(
            "source",
            "demo",
            column_row(column_comment=""),
            password=PASSWORD,
            include_relationships=True,
            scheme="mariadb",
        )
    )
    assert "description" not in blank.model_fields_set


def test_dictionary_indexes_sequences_and_ordered_composite_keys():
    # MariaDB's versioned dictionary is adapted without querying nonexistent MySQL-only columns.
    # Case-sensitive sibling names must not mix their unique-key columns through dictionary collations.
    assert "BINARY k.TABLE_NAME=BINARY tc.TABLE_NAME" in queries.UNIQUE.text
    assert "BINARY k.CONSTRAINT_NAME=BINARY tc.CONSTRAINT_NAME" in queries.UNIQUE.text
    assert "IGNORED" in queries.INDEXES.text
    assert (
        "IS_VISIBLE AS" not in queries.INDEXES.text
        and "EXPRESSION AS" not in queries.INDEXES.text
    )
    assert "COALESCE(ENGINE, '') <> 'SEQUENCE'" in queries.TABLES.text
    assert "NULL AS table_rows" in queries.TABLES.text
    rows = [
        {
            "table_schema": "demo",
            "table_name": "child",
            "constraint_name": "fk",
            "constraint_type": "FOREIGN KEY",
            "column_name": name,
            "ordinal_position": i,
            "referenced_table_schema": "Other /#",
            "referenced_table_name": "parent",
            "referenced_column_name": target,
        }
        for i, name, target in [(1, "b", "y"), (2, "a", "x")]
    ]
    keys = key_metadata(
        "source", rows, PASSWORD, referential_constraints=[], scheme="mariadb"
    )
    fk = json_object(json_list(keys["child"]["foreign_keys"])[0])
    assert fk["columns"] == ["b", "a"] and fk["referenced_columns"] == ["y", "x"]
    mappings = [json_object(m) for m in json_list(fk["column_mappings"])]
    assert [m["ordinal_position"] for m in mappings] == [1, 2]
    assert (
        mappings[0]["target_external_qualified_name"]
        == "mariadb://source/Other%20%2F%23/parent/y"
    )


@pytest.mark.parametrize(
    "version", ["8.0.46", "10.5.28-MariaDB", None, "sensitive-unknown"]
)
def test_wrong_server_rejected_and_connection_closed(version):
    # Selecting MariaDB cannot silently run against an unsupported dictionary or leak server text in errors.
    adapter = MariaDBMetadataConnector(configuration(), PASSWORD, "source")
    with patch("app.connectors.mysql.connector.create_engine") as create:
        connection = create.return_value.connect.return_value.__enter__.return_value
        connection.scalar.side_effect = [1, version]
        with pytest.raises(ConnectorConfigurationError):
            adapter.test_connection()
        create.return_value.dispose.assert_called_once()


def test_shared_driver_special_password_and_actual_database_check():
    # URL.create retains special characters; TLS and socket timeouts use supported connector arguments.
    password = SecretStr("synthetic:@/#%?")
    adapter = MariaDBMetadataConnector(
        configuration(
            connection_options_json={
                "connect_timeout": 12,
                "read_timeout": 13,
                "write_timeout": 14,
            }
        ),
        password,
        "source",
    )
    with patch("app.connectors.mysql.connector.create_engine") as create:
        connection = create.return_value.connect.return_value.__enter__.return_value
        connection.scalar.side_effect = [1, "5.5.5-11.8.9-MariaDB-sensitive", "demo"]
        result = adapter.test_connection()
        args, kwargs = create.call_args
        assert args[0].password == password.get_secret_value()
        assert (
            kwargs["connect_args"]["read_timeout"] == 13
            and kwargs["connect_args"]["write_timeout"] == 14
        )
        assert result.server_version == "11.8.9-MariaDB"
        assert "sensitive" not in result.server_version
        create.return_value.dispose.assert_called_once()


@pytest.mark.parametrize(
    "errno,code",
    [
        (1045, "authentication_failed"),
        (2003, "connection_unavailable"),
        (1044, "permission_denied"),
        (1142, "permission_denied"),
        (1049, "database_not_found"),
        (2026, "certificate_validation_failed"),
    ],
)
def test_failures_sanitized(errno, code):
    # Driver diagnostics must never echo connection strings, source SQL or secrets.
    adapter = MariaDBMetadataConnector(configuration(), PASSWORD, "source")
    failure = adapter._error(
        DriverError(msg="sensitive-password", errno=errno), connecting=True
    )
    assert failure.error_code == code and "sensitive-password" not in str(failure)


def test_bounded_page_constraints_are_grouped(monkeypatch):
    # Unique/check evidence keeps exact object names and ordered columns, including JSON validation checks.
    adapter = MariaDBMetadataConnector(configuration(), PASSWORD, "source")

    def rows(connection, query, params):
        # Controlled dictionary responses cover composite keys absent from the live demo.
        assert params["tables"] == ["mixed"]
        if query is queries.UNIQUE:
            return [
                dict(table_name="mixed", name="uq", column_name=n, position=i)
                for i, n in [(1, "b"), (2, "a")]
            ]
        return [
            dict(
                table_name="mixed",
                name="json-check",
                expression="json_valid(`payload`)",
                level="Column",
            )
        ]

    monkeypatch.setattr("app.connectors.mariadb.connector._rows", rows)
    result = adapter._page_metadata(
        cast(Connection, None), {"database": "demo", "tables": ["mixed"]}
    )
    assert json_object(json_list(result["mixed"]["unique_constraints"])[0])[
        "columns"
    ] == ["b", "a"]
    assert (
        json_object(json_list(result["mixed"]["check_constraints"])[0])["expression"]
        == "json_valid(`payload`)"
    )


def test_tls_cannot_fallback_and_missing_database_is_not_successful_empty():
    # Required encryption and the selected database are verified by actual source-session queries.
    adapter = MariaDBMetadataConnector(
        configuration(ssl_mode="verify_identity"), PASSWORD, "source"
    )
    with patch("app.connectors.mysql.connector.create_engine") as create:
        connection = create.return_value.connect.return_value.__enter__.return_value
        connection.scalar.side_effect = [1, "11.8.9-MariaDB"]
        connection.execute.return_value.one.return_value = ("Ssl_cipher", "")
        with pytest.raises(ConnectorConfigurationError, match="TLS"):
            adapter.test_connection()
        create.return_value.dispose.assert_called_once()
    adapter = MariaDBMetadataConnector(configuration(), PASSWORD, "source")
    with patch("app.connectors.mysql.connector.create_engine") as create:
        connection = create.return_value.connect.return_value.__enter__.return_value
        connection.scalar.side_effect = [1, "11.8.9-MariaDB", None]
        with pytest.raises(ConnectorConfigurationError, match="unavailable"):
            adapter.test_connection()
        create.return_value.dispose.assert_called_once()
