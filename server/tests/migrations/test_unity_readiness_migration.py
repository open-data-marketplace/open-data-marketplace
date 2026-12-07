"""Readiness invalidation and immutable membership deploy/revert without touching public evidence."""

from alembic import command
from sqlalchemy import text


def test_readiness_migration_roundtrip(migration_catalogue):
    # Model alignment and triggers are checked in a disposable PostgreSQL schema, never the live test application.
    isolated, config = migration_catalogue
    command.check(config)
    with isolated.connect() as db:
        names = db.scalars(
            text(
                "SELECT tgname FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=current_schema() AND NOT t.tgisinternal"
            )
        ).all()
        assert all(
            name in names
            for name in [
                "guard_unity_claims_insert",
                "guard_unity_claims_update",
                "guard_unity_claims_delete",
                "invalidate_unity_targets_update",
                "invalidate_unity_targets_delete",
                "close_unity_readiness",
            ]
        )
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    command.check(config)
