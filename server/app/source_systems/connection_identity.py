"""Source connection revision keys shared by scans and provider inventory reads."""

import json
from hashlib import sha256

from fastapi import HTTPException
from pydantic import SecretStr

from app.connectors.duckdb_quack.configuration import DuckDBQuackConnectionOptions
from app.connectors.mongodb.configuration import MongoDBConnectionOptions
from app.connectors.sql_server.configuration import SQLServerConnectionOptions
from app.source_systems.model import SourceSystem, SourceSystemConnection
from app.source_systems.schemas import (
    MySQLConnectionOptions,
    SourceSystemConnectionCreate,
    SourceSystemConnectionRead,
)
from app.unity_catalog.configuration import UnityCatalogConnectionOptions


def configuration_key(source: SourceSystem, connection: SourceSystemConnection) -> str:
    """Reject results from changed source connections without coupling catalog reads to scan leases."""
    values = [
        source.code,
        source.source_type,
        source.is_active,
        connection.host,
        connection.port,
        connection.username,
        connection.database_name,
        connection.ssl_mode,
        connection.connection_options_json,
        connection.is_enabled,
        connection.credential_version,
        connection.encrypted_password,
    ]
    return sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


def credential_identity(
    connection: SourceSystemConnectionCreate | SourceSystemConnectionRead,
) -> tuple[object, ...]:
    """Identify where, how, and as whom a Source System authenticates."""
    options = connection.connection_options_json
    transport: tuple[object, ...] = ()
    ssl_mode = connection.ssl_mode
    username: str | None = connection.username
    match connection.connector_type:
        case "unity_catalog":
            unity = (
                options
                if isinstance(options, UnityCatalogConnectionOptions)
                else UnityCatalogConnectionOptions()
            )
            # Unity uses its protocol and app-wide TLS trust. The shared username is unused.
            username = None
            if ssl_mode in {None, "required", "verify_ca", "verify_identity"}:
                ssl_mode = None
            transport = (unity.protocol, unity.authentication)
        case "mongodb":
            mongo = (
                options
                if isinstance(options, MongoDBConnectionOptions)
                else MongoDBConnectionOptions()
            )
            transport = (
                mongo.auth_source,
                mongo.replica_set,
                mongo.srv,
                mongo.tls,
                mongo.tls_ca_file,
            )
        case "mysql" | "mariadb":
            mysql = (
                options
                if isinstance(options, MySQLConnectionOptions)
                else MySQLConnectionOptions()
            )
            transport = (mysql.verify_server_certificate, mysql.ssl_ca)
        case "sql_server":
            sql_server = (
                options
                if isinstance(options, SQLServerConnectionOptions)
                else SQLServerConnectionOptions()
            )
            transport = (sql_server.encrypt, sql_server.trust_server_certificate)
        case "duckdb":
            quack = (
                options
                if isinstance(options, DuckDBQuackConnectionOptions)
                else DuckDBQuackConnectionOptions()
            )
            transport = (quack.tls, quack.ssl_fingerprint)
        case "postgresql":
            ssl_mode = ssl_mode or "verify-full"

    # DNS names ignore case. An ODBC DSN is an operator-controlled identifier.
    host = (
        connection.host
        if connection.connector_type == "odbc"
        else connection.host.lower()
    )
    return (
        connection.connector_type,
        host,
        connection.port,
        username,
        connection.database_name,
        ssl_mode,
        *transport,
    )


def require_fresh_credential(
    stored: SourceSystemConnection,
    proposed: SourceSystemConnectionCreate | SourceSystemConnectionRead,
    password: SecretStr | None,
) -> None:
    """Reject credential reuse before testing or saving a different identity."""
    if (
        password is None
        and stored.encrypted_password
        and credential_identity(SourceSystemConnectionRead.model_validate(stored))
        != credential_identity(proposed)
    ):
        raise HTTPException(
            422,
            "Changing the Source connection identity requires a new credential. "
            "Save configuration and credential together.",
        )
