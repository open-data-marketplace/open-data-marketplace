"""Observation retention remains indexed without changing durable evidence."""

from alembic import command
from sqlalchemy import text


def test_page_lookup_roundtrip(migration_catalogue):
    # Exercise real PostgreSQL DDL only in the isolated migration fixture.
    isolated, config = migration_catalogue
    command.check(config)
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    command.check(config)
    with isolated.connect() as db:
        definition = db.scalar(
            text(
                "SELECT indexdef FROM pg_indexes WHERE schemaname=current_schema() "
                "AND indexname='ix_staged_observation_page'"
            )
        )
        assert definition is not None and "(page_id)" in definition
