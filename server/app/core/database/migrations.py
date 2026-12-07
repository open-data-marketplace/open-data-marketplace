"""Refuse to serve Marketplace against a database from a different release."""

from pathlib import Path

from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from alembic.util import CommandError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.database.session import engine

# Give operators the same recovery steps for an unreadable or incompatible database revision.
_MIGRATION_RECOVERY_INSTRUCTIONS = (
    "\n\nUse the same database settings as the server (server/.env or environment "
    "variables). From the repository root, run:\n"
    "  cd server\n"
    "  uv run --no-sync alembic upgrade head\n"
    "  uv run --no-sync alembic current\n"
    "\nAfter the migration succeeds, restart the server. For local development, "
    "run from server/:\n"
    "  uv run --no-sync uvicorn app.main:app --reload"
)

# Distinguish older pre-release schemas that reuse the same ledger in the selected schema.
_BASELINE_DIFFERENCES = text("""
    SELECT 'missing or incompatible column ' || expected.table_name || '.' || expected.column_name
    FROM (VALUES
        ('application_feature_scope', 'glossary_business_terms_enabled',
            CAST('pg_catalog.bool' AS pg_catalog.regtype), true),
        ('asset', 'marketplace_retired_at', CAST('pg_catalog.timestamp' AS pg_catalog.regtype), false),
        ('domain_feature_scope', 'glossary_business_terms_enabled',
            CAST('pg_catalog.bool' AS pg_catalog.regtype), true),
        ('source_filter_group', 'domain_id', CAST('pg_catalog.int4' AS pg_catalog.regtype), false),
        ('users', 'start_domain_id', CAST('pg_catalog.int4' AS pg_catalog.regtype), false)
    ) AS expected(table_name, column_name, column_type, required)
    WHERE NOT EXISTS (
        SELECT 1
        FROM pg_catalog.pg_namespace AS catalogue
        JOIN pg_catalog.pg_class AS relation ON relation.relnamespace = catalogue.oid
        JOIN pg_catalog.pg_attribute AS attribute ON attribute.attrelid = relation.oid
        WHERE catalogue.nspname = :schema
          AND relation.relname = expected.table_name
          AND relation.relkind IN ('r', 'p')
          AND attribute.attname = expected.column_name
          AND attribute.atttypid = expected.column_type
          AND attribute.attnum > 0
          AND NOT attribute.attisdropped
          AND attribute.attnotnull = expected.required
    )
    UNION ALL
    SELECT 'obsolete table ' || relation.relname
    FROM pg_catalog.pg_class AS relation
    JOIN pg_catalog.pg_namespace AS catalogue ON catalogue.oid = relation.relnamespace
    WHERE catalogue.nspname = :schema
      AND relation.relkind IN ('r', 'p')
      AND relation.relname IN ('design_import_job', 'design_physical_revision')
    ORDER BY 1
""")


class MigrationCompatibilityError(RuntimeError):
    """Sanitized release failure that is safe to show to an operator."""


def require_current_revision() -> tuple[str, ...]:
    # Derive the required revision from the shipped migrations, independently of the working directory.
    configuration = Path(__file__).resolve().parents[3] / "alembic.ini"
    try:
        required = set(
            ScriptDirectory.from_config(Config(str(configuration))).get_heads()
        )
    except (CommandError, OSError, ImportError, SyntaxError, KeyError):
        raise MigrationCompatibilityError(
            "Server startup aborted: cannot load the required database revision. "
            "Include server/alembic.ini and server/migrations in the deployment."
        ) from None
    if not required:
        raise MigrationCompatibilityError(
            "Server startup aborted: the application has no Alembic migration head. "
            "Check that the deployment includes its database migrations."
        )

    # Read the ledger and capabilities from one schema and one read-only snapshot.
    try:
        with engine.connect() as connection:
            connection.execute(
                text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            )
            schema = connection.scalar(text("SELECT pg_catalog.current_schema()"))
            if not isinstance(schema, str):
                raise MigrationCompatibilityError(
                    "Server startup aborted: no PostgreSQL catalogue schema is selected. "
                    "Check the database role and search_path."
                )
            current = set(
                MigrationContext.configure(
                    connection, opts={"version_table_schema": schema}
                ).get_current_heads()
            )
            differences = (
                connection.scalars(_BASELINE_DIFFERENCES, {"schema": schema}).all()
                if current == required
                else ()
            )
    except SQLAlchemyError:
        # Database errors may contain connection details, so expose only operator guidance.
        raise MigrationCompatibilityError(
            "Server startup aborted: could not verify the database migration revision and schema. "
            "Check database connectivity and permissions first."
            + _MIGRATION_RECOVERY_INSTRUCTIONS
        ) from None

    if current != required:
        # Report both releases so operators can distinguish an unmigrated database from a mismatched deployment.
        actual = ", ".join(sorted(current)) or "unversioned (no applied migrations)"
        expected = ", ".join(sorted(required))
        raise MigrationCompatibilityError(
            "Server startup aborted: database migration required before startup. "
            f"Current database revision(s): {actual}. "
            f"Required application revision(s): {expected}. "
            "If the database belongs to a newer release, deploy the matching "
            "application version first." + _MIGRATION_RECOVERY_INSTRUCTIONS
        )
    if differences:
        # A matching historical revision cannot make an earlier physical catalogue safe to use.
        raise MigrationCompatibilityError(
            "Server startup aborted: database revision matches, but the catalogue schema "
            "is incompatible with this release. Detected "
            f"{', '.join(differences)}. The PostgreSQL baseline supports fresh installations. "
            "A retained catalogue requires a separately reviewed transition. Keep the retained "
            "database intact and use its matching application release. Do not stamp or reset it."
        )
    return tuple(sorted(required))
