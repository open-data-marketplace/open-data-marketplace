"""Completion access paths are reversible without changing retained scanner evidence."""

from alembic import command
from sqlalchemy import text


def test_completion_probe_roundtrip(migration_catalogue):
    # Only the disposable catalogue is changed; public failed generations remain immutable.
    isolated, config = migration_catalogue
    command.check(config)
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    command.check(config)
    with isolated.connect() as db:
        definitions = (
            db.execute(
                text(
                    "SELECT indexdef FROM pg_indexes WHERE schemaname=current_schema() AND indexname IN ('ix_staged_change_unapplied','ix_staged_change_unverified','ix_staged_change_missing')"
                )
            )
            .scalars()
            .all()
        )
        assert len(definitions) == 3
        assert all(
            "WHERE" in value and "run_id, epoch, id" in value for value in definitions
        )
