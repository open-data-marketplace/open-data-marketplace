from logging.config import fileConfig

from alembic import context
from psycopg import Connection as PsycopgConnection
from sqlalchemy import Connection, Index, Table, engine_from_config, event, pool, text
from sqlalchemy.sql.elements import ColumnElement

from app.core.config import DATABASE_URL, application_environment
from app.core.database import model_registry  # noqa: F401
from app.core.database.base import Base

config = context.config
config.set_main_option(
    "sqlalchemy.url",
    DATABASE_URL.render_as_string(hide_password=False).replace("%", "%%"),
)

if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    # Offline SQL remains a review artifact; execution uses transactional PostgreSQL DDL.
    context.configure(
        url=DATABASE_URL.render_as_string(hide_password=False),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        transactional_ddl=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def _reflect_source_key_collations(connection: Connection, schema: str):
    # SQLAlchemy omits index-key collations; restore the physical value before Alembic computes signatures.
    def restore_index(index: Index, table: Table) -> None:
        # Restore only known exact-case access paths, never ORM metadata.
        positions = {
            "ix_asset_source_locator_c": (1, 2),
            "ix_asset_source_external_id_c": (1, 2),
            "ix_asset_scope_override_desc": (0, 3),
        }
        position, arity = positions.get(index.name or "", (-1, 0))
        if (
            position < 0
            or table.metadata is target_metadata
            or len(index.expressions) != arity
            or not isinstance(index.expressions[position], ColumnElement)
        ):
            return
        collation = connection.scalar(
            text(
                "SELECT col.collname FROM pg_index ix JOIN pg_class idx ON idx.oid=ix.indexrelid JOIN pg_namespace ns ON ns.oid=idx.relnamespace JOIN pg_collation col ON col.oid=ix.indcollation[:position] WHERE ns.nspname=:schema AND idx.relname=:name"
            ),
            {"schema": schema, "name": index.name, "position": position},
        )
        if collation is not None:
            expressions = list(index.expressions)
            expression = index.expressions[position]
            assert isinstance(expression, ColumnElement)
            expressions[position] = expression.collate(collation)
            index.expressions = expressions

    return restore_index


def migrate_connection(connection: Connection) -> None:
    # Keep isolated test schemas separate from the application's public catalogue.
    if connection.dialect.name != "postgresql":
        raise RuntimeError("Migrations require PostgreSQL 16 or newer")
    # Autocommit migration probes need a temporary session setting; ordinary DDL keeps it transaction-local.
    driver = connection.connection.driver_connection
    if application_environment() == "PRODUCTION" and (
        not isinstance(driver, PsycopgConnection)
        or not driver.pgconn.ssl_in_use
        or driver.info.get_parameters().get("sslmode") != "verify-full"
    ):
        # An injected Alembic connection must meet the same policy as the CLI connection.
        raise RuntimeError(
            "Production migrations require PostgreSQL TLS with sslmode=verify-full"
        )
    autocommit = bool(getattr(driver, "autocommit", False))
    previous_zone = connection.scalar(text("SHOW TIME ZONE"))
    connection.execute(
        text("SELECT set_config('TimeZone', 'UTC', :local)"),
        {"local": not autocommit},
    )
    restore_index = None
    # Autocommit fixture connections still need one atomic migration chain when a later guard refuses reversal.
    if autocommit:
        connection.exec_driver_sql("BEGIN")
    try:
        schema = connection.scalar(text("SELECT current_schema()"))
        assert isinstance(schema, str)
        restore_index = _reflect_source_key_collations(connection, schema)
        event.listen(Index, "after_parent_attach", restore_index)
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            version_table_schema=schema,
            transactional_ddl=True,
            compare_type=True,
            # Explicit version placement must not appear as an ORM table to remove.
            include_name=lambda name, kind, _parents: (
                kind != "table" or name != "alembic_version"
            ),
        )
        # Rejected downgrade guards must undo earlier steps even when the caller owns the outer transaction.
        with connection.begin_nested():
            with context.begin_transaction():
                context.run_migrations()
        if autocommit:
            connection.exec_driver_sql("COMMIT")
    except BaseException:
        # Undo every earlier revision in this attempt, including an index removed before a staging guard.
        if autocommit and not connection.closed and not connection.invalidated:
            connection.exec_driver_sql("ROLLBACK")
        raise
    finally:
        if restore_index is not None:
            event.remove(Index, "after_parent_attach", restore_index)
        # Caller-owned autocommit connections retain their timezone even after a rejected migration.
        if autocommit and not connection.closed and not connection.invalidated:
            connection.execute(
                text("SELECT set_config('TimeZone', :previous, false)"),
                {"previous": previous_zone},
            )


def run_migrations_online() -> None:
    # Honor an explicitly supplied connection; ordinary CLI migrations keep the configured database.
    supplied = config.attributes.get("connection")
    if isinstance(supplied, Connection):
        migrate_connection(supplied)
        return
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        # PostgreSQL DDL and revision bookkeeping succeed or roll back together.
        with connection.begin():
            migrate_connection(connection)


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
