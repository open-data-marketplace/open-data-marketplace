"""Frozen input and complete-key indexes have an explicit reversible PostgreSQL deployment path."""

from alembic import command
from sqlalchemy import text


def test_identity_validation_roundtrip(migration_catalogue):
    # Migration tests own their schema and cannot change the active development application's evidence.
    isolated, config = migration_catalogue
    command.check(config)
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    command.check(config)
    with isolated.connect() as db:
        indexes = db.execute(
            text(
                "SELECT indexname,indexdef FROM pg_indexes WHERE schemaname=current_schema() AND indexname IN ('ix_staged_validation_identity','ix_staged_validation_locator')"
            )
        ).all()
        assert len(indexes) == 2
        assert all(
            "bigint" in definition and "epoch" in definition and "id" in definition
            for _, definition in indexes
        )
        guards = db.execute(
            text(
                "SELECT t.tgname,pg_get_triggerdef(t.oid) FROM pg_trigger t JOIN pg_class c ON c.oid=t.tgrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=current_schema() AND t.tgname LIKE 'guard_unity_frozen_%' ORDER BY t.tgname"
            )
        ).all()
        assert len(guards) == 6
        assert all("FOR EACH STATEMENT" in definition for _, definition in guards)
