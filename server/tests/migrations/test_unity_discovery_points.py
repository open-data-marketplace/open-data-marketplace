"""Discovery access paths roundtrip without changing retained evidence."""

from alembic import command
from sqlalchemy import text


def test_discovery_points_roundtrip(migration_catalogue):
    # DDL runs only in the migration fixture's disposable PostgreSQL schema.
    isolated, config = migration_catalogue
    command.check(config)
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    command.check(config)
    with isolated.connect() as db:
        definitions = db.execute(
            text(
                "SELECT indexname,indexdef FROM pg_indexes WHERE schemaname=current_schema() AND indexname IN ('ix_staged_observation_parent_point','ix_staged_observation_version_point')"
            )
        ).all()
        assert len(definitions) == 2
        assert all("(run_id + 0)" in definition for _, definition in definitions)
        valid = db.scalar(
            text(
                "SELECT bool_and(i.indisvalid) FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=current_schema() AND c.relname IN ('ix_staged_observation_parent_point','ix_staged_observation_version_point')"
            )
        )
        assert valid is True
