"""Database-free checks for frozen baseline DDL and fail-closed deployment guards."""

import re
from importlib import import_module
from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.dialects import postgresql

from app.core.database import model_registry  # noqa: F401
from app.core.database.base import Base
from migrations import baseline


def test_offline_upgrade_contains_complete_grouped_postgresql_schema() -> None:
    # Deployment SQL includes native types, every relationship, and protections before reference data.
    output = StringIO()
    config = Config(
        str(Path(__file__).resolve().parents[2] / "alembic.ini"), output_buffer=output
    )
    # Freeze baseline counts and ordering even as later feature migrations add constraints.
    command.upgrade(config, "pg_0005_reference_data", sql=True)
    sql = output.getvalue()
    tables = [
        name
        for name in re.findall(r"CREATE TABLE ([a-z_]+) \(", sql)
        if name != "alembic_version"
    ]
    assert len(tables) == len(set(tables)) == 146
    assert set(tables) == set(Base.metadata.tables)
    assert not re.search(r"DROP TABLE|RENAME TO|DROP COLUMN", sql)
    assert sql.count("FOREIGN KEY") == 342
    # Saved destinations clear safely when their Data Domain is removed.
    assert "ADD CONSTRAINT fk_users_start_domain" in sql
    assert "CREATE INDEX ix_users_start_domain_id" in sql
    assert len(re.findall(r"CREATE TRIGGER ", sql)) == 195
    assert len(re.findall(r"CREATE TYPE .* AS ENUM", sql)) == 72
    assert "JSONB" in sql and "TIMESTAMP WITHOUT TIME ZONE" in sql
    assert "CREATE TABLE marketplace_catalog_assignment" in sql
    assert sql.index("FOREIGN KEY") > sql.rindex("CREATE TABLE ")
    assert sql.index("CREATE TRIGGER asset_history_immutable") > sql.rindex(
        "FOREIGN KEY"
    )
    assert sql.count('INSERT INTO "') == 81
    assert sql.index('INSERT INTO "') > sql.rindex("CREATE TRIGGER ")
    assert "pg_0005_reference_data" in sql
    assert "marketplace_touch_updated_at" in sql
    assert "deterministic = false" in sql


@pytest.fixture
def guarded_operation(monkeypatch: pytest.MonkeyPatch):
    # Model deployment preconditions without ever borrowing a real database connection.
    operation = MagicMock()
    operation.get_context.return_value.as_sql = False
    connection = operation.get_bind.return_value
    connection.dialect = postgresql.dialect()
    connection.dialect.server_version_info = (16, 0)

    def scalar(statement):
        # Safety queries and retained-data queries are distinct deployment decisions.
        sql = str(statement)
        if sql == "SHOW server_encoding":
            return "UTF8"
        if sql == "SELECT current_schema()":
            return "marketplace_fixture_" + "a" * 32
        return None

    connection.scalar.side_effect = scalar
    inspector = MagicMock()
    inspector.get_table_names.return_value = ["alembic_version"]
    inspector.get_view_names.return_value = []
    inspector.get_materialized_view_names.return_value = []
    monkeypatch.setattr(baseline, "op", operation)
    monkeypatch.setattr(baseline.sa, "inspect", lambda _: inspector)
    return operation, connection, inspector


@pytest.mark.parametrize("existing", ["table", "view", "materialized_view"])
def test_existing_installations_are_rejected_before_application_ddl(
    guarded_operation, existing: str
) -> None:
    # PostgreSQL materialized views are retained catalogue objects too.
    operation, _connection, inspector = guarded_operation
    if existing == "table":
        inspector.get_table_names.return_value.append("users")
    elif existing == "view":
        inspector.get_view_names.return_value.append("retained_view")
    else:
        inspector.get_materialized_view_names.return_value.append("retained_snapshot")
    with pytest.raises(RuntimeError, match="requires an empty schema"):
        baseline.require_new_catalogue()
    operation.execute.assert_not_called()


def test_incompatible_database_encoding_fails_before_application_ddl(
    guarded_operation,
) -> None:
    # ICU search contracts require UTF8 rather than a lossy legacy database encoding.
    operation, connection, _inspector = guarded_operation
    connection.scalar.side_effect = None
    connection.scalar.return_value = "LATIN1"
    with pytest.raises(RuntimeError, match="UTF8 PostgreSQL database"):
        baseline.require_new_catalogue()
    operation.execute.assert_not_called()


@pytest.mark.parametrize(
    "dialect,version", [("mysql", (8, 0)), ("sqlite", (3,)), ("postgresql", (15,))]
)
def test_unsupported_backends_are_rejected_before_inspection(
    guarded_operation, dialect, version
) -> None:
    # A previous MySQL installation cannot accidentally receive PostgreSQL DDL.
    operation, connection, inspector = guarded_operation
    connection.dialect = MagicMock()
    connection.dialect.name = dialect
    connection.dialect.server_version_info = version
    with pytest.raises(RuntimeError, match="requires PostgreSQL 16"):
        baseline.require_new_catalogue()
    inspector.get_table_names.assert_not_called()
    operation.execute.assert_not_called()


def test_fresh_schema_passes_without_application_ddl(guarded_operation) -> None:
    # The safety check inspects only its explicitly selected schema.
    operation, _connection, inspector = guarded_operation
    baseline.require_new_catalogue()
    inspector.get_table_names.assert_called_once_with(
        schema="marketplace_fixture_" + "a" * 32
    )
    operation.execute.assert_not_called()


def test_core_upgrade_checks_installation_safety_before_domain_ddl(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A rejected deployment must not leave the first application table behind.
    migration = import_module("migrations.versions.0001_core_schema")
    guard = MagicMock(side_effect=RuntimeError("unsafe installation"))
    execute = MagicMock()
    monkeypatch.setattr(migration, "require_new_catalogue", guard)
    monkeypatch.setattr(migration, "execute", execute)
    with pytest.raises(RuntimeError, match="unsafe installation"):
        migration.upgrade()
    guard.assert_called_once_with()
    execute.assert_not_called()


@pytest.mark.parametrize(
    "table_name", sorted(set(Base.metadata.tables) - baseline.REFERENCE_TABLES)
)
def test_every_business_table_blocks_destructive_downgrades(
    guarded_operation, table_name: str
) -> None:
    # Retained catalogue records and history are protected even when their parent records are gone.
    operation, connection, inspector = guarded_operation
    inspector.get_table_names.return_value = [
        "alembic_version",
        *baseline.REFERENCE_TABLES,
        table_name,
    ]
    connection.scalar.side_effect = lambda statement: (
        "marketplace_fixture_" + "a" * 32
        if str(statement) == "SELECT current_schema()"
        else 1
    )
    with pytest.raises(
        RuntimeError, match=f"while {table_name} contains business data"
    ):
        baseline.require_empty_business_data()
    assert connection.scalar.call_count == 2
    assert str(connection.scalar.call_args.args[0]).startswith("SELECT 1 FROM ")
    operation.execute.assert_not_called()


def test_reference_only_catalogue_can_be_reversed(guarded_operation) -> None:
    # Required platform definitions are not mistaken for user-authored catalogue evidence.
    operation, connection, inspector = guarded_operation
    inspector.get_table_names.return_value = [
        "alembic_version",
        *baseline.REFERENCE_TABLES,
    ]
    baseline.require_empty_business_data()
    assert connection.scalar.call_count == 1
    operation.execute.assert_not_called()


def test_empty_business_tables_can_be_reversed(guarded_operation) -> None:
    # Reversal of a fresh installation reads every business table without changing it.
    operation, connection, inspector = guarded_operation
    inspector.get_table_names.return_value = ["alembic_version", *Base.metadata.tables]
    baseline.require_empty_business_data()
    assert connection.scalar.call_count == 1 + len(
        set(Base.metadata.tables) - baseline.REFERENCE_TABLES
    )
    operation.execute.assert_not_called()


def test_offline_downgrade_cannot_bypass_data_retention(guarded_operation) -> None:
    # SQL-only rollback generation has no way to prove a catalogue is empty.
    operation, connection, _inspector = guarded_operation
    operation.get_context.return_value.as_sql = True
    with pytest.raises(RuntimeError, match="online empty-catalogue check"):
        baseline.require_empty_business_data()
    connection.scalar.assert_not_called()
    operation.execute.assert_not_called()


@pytest.mark.parametrize(
    "revision",
    [
        "pg_0001_core_schema",
        "pg_0002_catalogue_schema",
        "pg_0003_relationship_constraints",
        "pg_0004_database_protections",
        "pg_0005_reference_data",
    ],
)
def test_every_downgrade_checks_retention_before_executing_ddl(
    monkeypatch: pytest.MonkeyPatch, revision: str
) -> None:
    # Direct revision calls cannot remove even one guard before checking the whole catalogue.
    migration = import_module(f"migrations.versions.{revision.removeprefix('pg_')}")
    guard = MagicMock(side_effect=RuntimeError("retained business evidence"))
    execute = MagicMock()
    monkeypatch.setattr(migration, "require_empty_business_data", guard)
    monkeypatch.setattr(migration, "execute", execute)
    with pytest.raises(RuntimeError, match="retained business evidence"):
        migration.downgrade()
    guard.assert_called_once_with()
    execute.assert_not_called()
