"""PostgreSQL catalogue resets; the legacy filename preserves existing test imports."""

from sqlalchemy import Connection

from app.core.database.base import Base


def clear_test_database(connection: Connection) -> None:
    # Partial catalogue resets leave dangling owners and corrupt later migration tests.
    if connection.dialect.name != "postgresql" or not (
        connection.engine.url.database or ""
    ).endswith("_test"):
        raise RuntimeError(
            "Catalogue resets require an isolated PostgreSQL *_test database"
        )
    schema = connection.exec_driver_sql("SELECT current_schema()").scalar_one()
    if not schema.startswith("marketplace_fixture_") or len(schema) != 52:
        raise RuntimeError("Catalogue resets require a fixture-owned unique schema")
    # One atomic reset handles cycles without disabling foreign keys or immutable-history guards.
    quote = connection.dialect.identifier_preparer.quote_identifier
    tables = [
        f"{quote(schema)}.{quote(table.name)}"
        for table in Base.metadata.tables.values()
        if table.name != "agent_generation_capacity"
    ]
    connection.exec_driver_sql("TRUNCATE " + ", ".join(tables) + " RESTART IDENTITY")
