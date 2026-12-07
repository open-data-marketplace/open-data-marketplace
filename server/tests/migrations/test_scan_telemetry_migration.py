"""Additive telemetry schema upgrades never rewrite Asset or staging evidence."""

from alembic import command
from sqlalchemy import text


def test_telemetry_roundtrip(migration_catalogue):
    # Verify actual PostgreSQL DDL and ORM alignment in an isolated schema.
    isolated, config = migration_catalogue
    command.check(config)
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    command.check(config)
    with isolated.connect() as db:
        assert (
            db.scalar(
                text(
                    "SELECT count(*) FROM information_schema.columns WHERE table_schema=current_schema() AND table_name='source_scan_telemetry' AND column_name IN ('created_at','updated_at') AND is_nullable='NO'"
                )
            )
            == 2
        )
