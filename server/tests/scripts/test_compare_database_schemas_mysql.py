"""Compare real PostgreSQL structures only inside fixture-owned test schemas."""

from uuid import uuid4

import pytest
from sqlalchemy import event, text
from sqlalchemy.exc import DBAPIError

from app.core.database.base import Base
from app.core.database.session import engine
from scripts.compare_database_schemas import capture_schema, compare_schemas

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database ending in _test",
)


def test_capture_preserves_read_only_transaction_and_search_path(mysql_catalogue):
    # Structural inspection must work without writes or changing the caller's selected schema.
    isolated, _config = mysql_catalogue
    with isolated.connect() as connection:
        connection.execute(text("SET TRANSACTION READ ONLY"))
        prior_path = connection.scalar(text("SHOW search_path"))
        snapshot = capture_schema(connection)
        assert connection.scalar(text("SHOW search_path")) == prior_path
        assert connection.scalar(text("SHOW transaction_read_only")) == "on"
        assert snapshot["database:defaults"]["encoding"] == "UTF8"
        assert (
            snapshot["collation:marketplace_ai_ci"]["icu_locale"] == "und-u-ks-level1"
        )
        assert (
            snapshot["collation:marketplace_as_ci"]["icu_locale"] == "und-u-ks-level2"
        )
        # The deployed schema includes all current model tables and Alembic bookkeeping.
        relations = {
            key.removeprefix("relation:")
            for key in snapshot
            if key.startswith("relation:")
        }
        assert relations == set(Base.metadata.tables) | {"alembic_version"}


def test_capture_failure_preserves_original_error_and_pending_caller_work(
    mysql_catalogue,
):
    # A failed catalogue query must not mask its SQLSTATE or roll back the caller's earlier changes.
    isolated, _config = mysql_catalogue
    username = f"comparison-{uuid4().hex}"

    def fail_catalogue_query(
        _connection, _cursor, statement, parameters, _context, _many
    ):
        # Inject a genuine PostgreSQL error after capture has changed its local search path.
        if "datcollate AS collation" in statement:
            return "SELECT missing_schema_comparison_field", {}
        return statement, parameters

    with isolated.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(
                text(
                    "INSERT INTO users (username,password,email) "
                    "VALUES (:username,'unused','')"
                ),
                {"username": username},
            )
            prior_path = connection.scalar(text("SHOW search_path"))
            event.listen(
                connection, "before_cursor_execute", fail_catalogue_query, retval=True
            )
            try:
                with pytest.raises(DBAPIError) as failure:
                    capture_schema(connection)
            finally:
                event.remove(connection, "before_cursor_execute", fail_catalogue_query)
            assert getattr(failure.value.orig, "sqlstate", None) == "42703"
            assert transaction.is_active
            assert connection.scalar(text("SHOW search_path")) == prior_path
            assert (
                connection.scalar(
                    text("SELECT count(*) FROM users WHERE username=:username"),
                    {"username": username},
                )
                == 1
            )
        finally:
            transaction.rollback()


def test_independent_schema_comparison_detects_an_added_index(
    mysql_catalogue, migration_catalogue
):
    # Equal fresh schemas compare cleanly, but a real extra index remains visible to operators.
    source, _source_config = mysql_catalogue
    target, _target_config = migration_catalogue
    with source.connect() as connection:
        original = capture_schema(connection)
    with target.connect() as connection:
        assert compare_schemas(original, capture_schema(connection)) == []
    with target.begin() as connection:
        connection.execute(text("CREATE INDEX comparison_domain_icon ON domain (icon)"))
    with target.connect() as connection:
        assert compare_schemas(original, capture_schema(connection)) == [
            "Unexpected target object: index:comparison_domain_icon"
        ]
