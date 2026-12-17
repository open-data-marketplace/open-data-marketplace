"""ODBC metadata is name-scoped and cannot establish that an Asset is missing."""

import os
from collections import Counter
from datetime import datetime
from unittest.mock import MagicMock, patch

import pyodbc
import pytest
from pydantic import SecretStr, ValidationError

from app.connectors.errors import ConnectorConfigurationError, ConnectorConnectionError
from app.connectors.models import DiscoveryScope
from app.connectors.odbc.configuration import ODBCConnectionOptions
from app.connectors.odbc.connector import ODBCMetadataConnector
from app.connectors.odbc.mapping import ODBCSyncPolicy, locator
from app.source_systems.model import SourceSystem
from app.source_systems.scan_service import chain_for_name
from app.source_systems.schemas import (
    SourceSystemConnectionRead,
    SourceSystemConnectionTest,
)


def connector(
    dsn: str = "fixture",
    password: str = "dummy",
    schemas: list[str] | None = None,
) -> ODBCMetadataConnector:
    # Construct the read contract through the same options validator as the worker.
    now = datetime.now()
    config = SourceSystemConnectionRead(
        id=1,
        source_system_id=1,
        connector_type="odbc",
        host=dsn,
        port=1,
        database_name=None,
        username="odbc_reader",
        credentials_configured=True,
        connection_options_json=ODBCConnectionOptions(schemas=schemas),
        ssl_mode=None,
        is_enabled=True,
        credential_version=1,
        last_connection_test_at=None,
        last_connection_test_status=None,
        last_connection_test_message=None,
        created_at=now,
        updated_at=now,
    )
    return ODBCMetadataConnector(
        config, SecretStr(password), source_system_code="demo", batch_size=3
    )


@pytest.mark.parametrize("dsn", ["host;DRIVER=other", "{other}", "a" * 33])
def test_rejects_non_dsn_endpoints(dsn: str) -> None:
    # The registration API cannot select driver attributes or connection-string fragments.
    with pytest.raises(ValidationError, match="ODBC requires a configured DSN"):
        SourceSystemConnectionTest(
            connector_type="odbc",
            host=dsn,
            port=1,
            username="reader",
            password=SecretStr("dummy"),
        )


def test_driver_diagnostics_and_credentials_stay_private() -> None:
    # Driver output may contain credentials, and credential text cannot override the named DSN.
    with patch.object(
        pyodbc, "connect", side_effect=pyodbc.Error("08001", "private driver output")
    ) as connect:
        with pytest.raises(ConnectorConfigurationError):
            connector(password="secret;DSN=other").test_connection()
        connect.assert_not_called()
        with pytest.raises(ConnectorConnectionError) as failure:
            connector().test_connection()
        assert "private driver output" not in str(failure.value)
        assert failure.value.__suppress_context__


@pytest.mark.parametrize(
    "parts",
    [
        ("db", "table", "Order/Items"),
        ("db", "schema", "Sales.Data", "table", "Order/Items"),
    ],
)
def test_scan_policy_keeps_exact_ancestry(parts: tuple[str, ...]) -> None:
    # Both schema-less and schema-aware drivers resolve a column's true relation ancestor.
    table = locator("demo", *parts)
    column = locator("demo", *parts, "column", "SKU_Code")
    nodes = chain_for_name(
        SourceSystem(code="demo", source_type="odbc"), column, "column"
    )
    assert [node.name for node in nodes] == [
        part for part in parts if part not in {"schema", "table"}
    ]
    assert nodes[-1].canonical_identity == table
    assert nodes[-1].parent_identity == nodes[-2].canonical_identity
    policy = ODBCSyncPolicy("demo", DiscoveryScope(), {})
    assert not policy.includes_missing(
        "column", column, {"connector_type": "odbc"}, {"db"}
    )


def test_driver_remarks_and_types_are_discovered_without_credentials() -> None:
    # The standard catalog row positions carry descriptions even without named driver fields.
    adapter = connector(password="credential")
    connection = MagicMock()
    connection.getinfo.return_value = "sales"
    cursor = connection.cursor.return_value
    cursor.tables.return_value = [("sales", "public", "orders", "TABLE", "Orders")]
    column: list[str | int | None] = [None] * 17
    column[:6] = ["sales", "public", "orders", "id", 0, "BIGINT"]
    column[11], column[16] = "Identifier credential", 1
    cursor.columns.return_value = [column]
    with patch.object(adapter, "_connect") as connect:
        connect.return_value.__enter__.return_value = connection
        assets = [
            asset
            for batch in adapter.discover(DiscoveryScope())
            for asset in batch.assets
        ]
    assert adapter.capabilities.supports_comments
    assert [asset.description for asset in assets] == [
        None,
        None,
        "Orders",
        "Identifier [redacted]",
    ]
    assert assets[-1].attributes["data_type"] == "BIGINT"


@pytest.mark.parametrize(
    ("driver", "schemas", "counts"),
    [
        (
            "POSTGRES",
            ["sales", "archive"],
            {"database": 1, "schema": 2, "table": 4, "view": 1, "column": 13},
        ),
        ("MARIADB", None, {"database": 1, "table": 3, "view": 1, "column": 11}),
    ],
)
def test_live_fixture_inventory(
    driver: str, schemas: list[str] | None, counts: dict[str, int]
) -> None:
    # Opt in with the seeded fixture DSNs; this reads real ODBC catalog rows without resetting the sources.
    dsn = os.getenv(f"ODBC_TEST_{driver}_DSN")
    password = os.getenv("ODBC_TEST_READER_PASSWORD")
    if not dsn or not password:
        pytest.skip(
            "Set the fixture DSN and reader password to exercise a live ODBC driver"
        )
    adapter = connector(dsn, password, schemas)
    assert adapter.test_connection().success
    scope = DiscoveryScope()
    first = list(adapter.discover(scope))
    assets = [asset for batch in first for asset in batch.assets]
    assert Counter(asset.asset_type_code for asset in assets) == counts
    assert any(asset.name == "SKU_Code" for asset in assets)
    assert all(asset.name != "internal_notes" for asset in assets)
    assert all(len(batch.assets) <= 3 for batch in first)
    assert first[-1].is_complete
    assert first[-1].enumerations[0].status == "limited"
    by_name = {asset.external_qualified_name: asset for asset in assets}
    for asset in assets:
        if asset.parent_external_qualified_name:
            assert asset.parent_external_qualified_name in by_name
    assert {
        asset.external_id for batch in adapter.discover(scope) for asset in batch.assets
    } == {asset.external_id for asset in assets}

    # An empty scope still carries limited evidence through finalization.
    empty = list(adapter.discover(DiscoveryScope(databases=("unknown_database",))))
    assert not empty[-1].assets
    assert empty[-1].enumerations[0].status == "limited"
