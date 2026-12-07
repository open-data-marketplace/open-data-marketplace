"""Check production transport policy for draft tests and saved Source Systems."""

import json
from datetime import UTC, datetime
from unittest.mock import patch

import pytest
from pydantic import SecretStr

from app.connectors.egress import SourceTransportDenied
from app.connectors.mysql.connector import MySQLMetadataConnector
from app.connectors.postgresql.connector import PostgreSQLMetadataConnector
from app.connectors.registry import create_default_registry
from app.connectors.sql_server.configuration import DRIVER
from app.source_systems.operations_service import _test_configuration
from app.source_systems.schemas import SourceSystemConnectionRead


@pytest.fixture(autouse=True)
def register_sql_server(monkeypatch):
    # Exercise SQL Server policy on hosts without the optional native driver.
    monkeypatch.setattr("pyodbc.drivers", lambda: [DRIVER])


def configuration(
    connector: str, mode: str | None, options: dict[str, bool]
) -> SourceSystemConnectionRead:
    # Use the same redacted connection shape as a worker loading stored settings.
    now = datetime.now(UTC)
    return SourceSystemConnectionRead.model_validate(
        {
            "id": 1,
            "source_system_id": 1,
            "connector_type": connector,
            "host": "source.example",
            "port": 1234,
            "database_name": "metadata",
            "username": "reader",
            "ssl_mode": mode,
            "connection_options_json": options,
            "credentials_configured": True,
            "is_enabled": True,
            "credential_version": 1,
            "last_connection_test_at": None,
            "last_connection_test_status": None,
            "last_connection_test_message": None,
            "created_at": now,
            "updated_at": now,
        }
    )


@pytest.mark.parametrize(
    ("connector", "mode", "options"),
    [
        ("mysql", "disabled", {}),
        ("mysql", "preferred", {}),
        ("mysql", "required", {}),
        ("mysql", "verify_ca", {}),
        ("mysql", "verify_identity", {"verify_server_certificate": False}),
        ("mysql", None, {}),
        ("mariadb", "disabled", {}),
        ("postgresql", "disable", {}),
        ("postgresql", "allow", {}),
        ("postgresql", "prefer", {}),
        ("postgresql", "require", {}),
        ("postgresql", "verify-ca", {}),
        ("mongodb", None, {"tls": False}),
        ("mongodb", None, {"tls": False, "srv": True}),
        ("sql_server", None, {"encrypt": False}),
        ("sql_server", None, {"trust_server_certificate": True}),
    ],
)
def test_approved_destination_still_requires_authenticated_tls(
    monkeypatch, connector, mode, options
):
    # Reject unsafe settings in registry construction before any driver or scan can run.
    monkeypatch.setenv("ENV", "PRODUCTION")
    monkeypatch.setenv("SOURCE_EGRESS_ALLOWLIST", json.dumps(["source.example:1234"]))
    config = configuration(connector, mode, options)
    password = SecretStr("fixture-password")
    with pytest.raises(SourceTransportDenied):
        create_default_registry().create(
            connector,
            configuration=config,
            password=password,
            source_system_code="source",
        )

    # The connection-test caller surfaces a stable, sanitized configuration error.
    result = _test_configuration(config, password, "source")
    assert result.success is False
    assert result.error_code == "invalid_configuration"
    assert result.sanitized_message == SourceTransportDenied.user_message


@pytest.mark.parametrize(
    ("environment", "connector", "mode", "options"),
    [
        ("PRODUCTION", "mysql", "verify_identity", {}),
        ("PRODUCTION", "mariadb", "verify_identity", {}),
        ("PRODUCTION", "postgresql", "verify-full", {}),
        ("PRODUCTION", "postgresql", None, {}),
        ("PRODUCTION", "mongodb", None, {}),
        ("PRODUCTION", "sql_server", None, {}),
        ("DEVELOPMENT", "mysql", "disabled", {}),
        ("DEVELOPMENT", "postgresql", "disable", {}),
        ("DEVELOPMENT", "mongodb", None, {"tls": False}),
        ("DEVELOPMENT", "sql_server", None, {"trust_server_certificate": True}),
    ],
)
def test_registry_accepts_verified_tls_and_keeps_development_modes(
    monkeypatch, environment, connector, mode, options
):
    # Verified connections remain usable and local fixtures may retain their original modes.
    monkeypatch.setenv("ENV", environment)
    monkeypatch.setenv("SOURCE_EGRESS_ALLOWLIST", json.dumps(["source.example:1234"]))
    adapter = create_default_registry().create(
        connector,
        configuration=configuration(connector, mode, options),
        password=SecretStr("fixture-password"),
        source_system_code="source",
    )
    assert adapter.connector_type == connector


def test_production_mysql_uses_fail_closed_driver_settings(monkeypatch):
    # Pin the driver and TLS flags because the transport must refuse plaintext before login.
    monkeypatch.setenv("ENV", "PRODUCTION")
    monkeypatch.setenv("SOURCE_EGRESS_ALLOWLIST", json.dumps(["source.example:1234"]))
    adapter = MySQLMetadataConnector(
        configuration("mysql", "verify_identity", {}),
        SecretStr("fixture-password"),
        "source",
    )
    with patch("app.connectors.mysql.connector.create_engine") as create_engine:
        adapter._engine()
    args = create_engine.call_args.kwargs["connect_args"]
    assert args["use_pure"] is True
    assert args["ssl_disabled"] is False
    assert args["ssl_verify_cert"] is True
    assert args["ssl_verify_identity"] is True


def test_production_postgresql_uses_certificate_verification(monkeypatch):
    # The libpq defaults must not override certificate verification through GSS negotiation.
    monkeypatch.setenv("ENV", "PRODUCTION")
    monkeypatch.setenv("SOURCE_EGRESS_ALLOWLIST", '["source.example:1234"]')
    adapter = PostgreSQLMetadataConnector(
        configuration=configuration("postgresql", None, {}),
        password=SecretStr("fixture-password"),
        source_system_code="source",
    )
    with patch("psycopg.Connection.connect") as connect:
        adapter._connect()
    assert connect.call_args.kwargs["sslmode"] == "verify-full"
    assert connect.call_args.kwargs["gssencmode"] == "disable"
