"""Keep destructive test setup guarded and foreign-key enforcement restored."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy import Connection
from sqlalchemy.dialects import postgresql

from tests.mysql_test_data import clear_test_database


def connection_for(dialect: str, database: str) -> MagicMock:
    # Exercise reset guards without connecting to any development or production database.
    connection = MagicMock(spec=Connection)
    connection.dialect = SimpleNamespace(
        name=dialect, identifier_preparer=postgresql.dialect().identifier_preparer
    )
    connection.engine = SimpleNamespace(url=SimpleNamespace(database=database))
    connection.exec_driver_sql.return_value.scalar_one.return_value = (
        "marketplace_fixture_" + "a" * 32
    )
    return connection


@pytest.mark.parametrize(
    ("dialect", "database"),
    [
        ("postgresql", "marketplace"),
        ("mysql", "marketplace_test"),
        ("sqlite", "marketplace_test"),
    ],
)
def test_reset_rejects_non_test_or_non_postgresql_connections(
    dialect: str, database: str
) -> None:
    connection = connection_for(dialect, database)
    with pytest.raises(RuntimeError, match="isolated PostgreSQL"):
        clear_test_database(connection)
    connection.exec_driver_sql.assert_not_called()
    connection.execute.assert_not_called()


def test_reset_failure_does_not_disable_foreign_keys() -> None:
    connection = connection_for("postgresql", "marketplace_test")
    connection.exec_driver_sql.side_effect = [
        SimpleNamespace(scalar_one=lambda: "marketplace_fixture_" + "a" * 32),
        RuntimeError("Deliberate reset failure"),
    ]
    with pytest.raises(RuntimeError, match="Deliberate reset failure"):
        clear_test_database(connection)
    assert connection.exec_driver_sql.call_count == 2
    assert connection.exec_driver_sql.call_args.args[0].startswith("TRUNCATE ")


def test_reset_preserves_admission_infrastructure_but_removes_leases() -> None:
    # Clearing catalogue records must not disable later Agent requests.
    connection = connection_for("postgresql", "marketplace_test")
    clear_test_database(connection)
    statement = connection.exec_driver_sql.call_args.args[0]
    assert "agent_generation_capacity" not in statement
    assert all(
        f'."{name}"' in statement
        for name in ("users", "domain", "asset", "agent_generation_lease")
    )


@pytest.mark.parametrize(
    "schema", ["public", "marketplace_demo", "marketplace_fixture_old"]
)
def test_reset_refuses_schemas_it_does_not_own(schema: str) -> None:
    # Even an explicitly isolated database may contain another suite's retained evidence.
    connection = connection_for("postgresql", "marketplace_test")
    connection.exec_driver_sql.return_value.scalar_one.return_value = schema
    with pytest.raises(RuntimeError, match="fixture-owned unique schema"):
        clear_test_database(connection)
    assert connection.exec_driver_sql.call_count == 1
