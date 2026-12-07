"""Check the startup gate against a migrated PostgreSQL catalogue without changing it."""

import pytest
from sqlalchemy import event

from app.core.database.migrations import require_current_revision
from app.core.database.session import engine

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database at Alembic head",
)


def test_head_database_passes_startup_without_schema_or_data_changes() -> None:
    # Startup reads revision and schema metadata. The deployment operator applies migrations.
    statements: list[str] = []

    def record(_connection, _cursor, statement, _parameters, _context, _many):
        # Capture SQL to ensure startup never repairs or modifies a database itself.
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        require_current_revision()
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert statements
    assert any("alembic_version" in statement for statement in statements)
    assert any("pg_catalog.pg_attribute" in statement for statement in statements)
    assert statements[0].strip().upper() == (
        "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
    )
    assert all(
        statement.lstrip().upper().startswith(("SELECT", "SHOW", "DESCRIBE"))
        for statement in statements[1:]
    )
