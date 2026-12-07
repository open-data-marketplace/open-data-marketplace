"""Comparison access paths are additive, reversible and aligned with PostgreSQL metadata."""

from alembic import command
from sqlalchemy import text


def test_comparison_windows_roundtrip(migration_catalogue):
    # Only this fixture's disposable schema is migrated; active application history is never reset.
    isolated, config = migration_catalogue
    command.check(config)
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    command.check(config)
    with isolated.connect() as db:
        rows = db.execute(
            text(
                "SELECT indexname,indexdef FROM pg_indexes WHERE schemaname=current_schema() AND indexname IN ('ix_asset_absence_window','ix_staged_change_accepted_targets')"
            )
        ).all()
        assert len(rows) == 2
        assert all(" WHERE " in definition for _, definition in rows)
