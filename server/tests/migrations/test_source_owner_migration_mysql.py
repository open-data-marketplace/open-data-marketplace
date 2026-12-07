"""Verify optional ownership against a fixture-owned PostgreSQL migration schema."""

import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.core.database.session import engine

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database ending in _test; run sequentially",
)


def test_current_schema_preserves_sources_and_enforces_optional_owners(
    migration_catalogue,
) -> None:
    # Exercise ownership defaults and referential integrity after all migrations.
    engine, config = migration_catalogue
    command.upgrade(config, "head")
    try:
        with engine.begin() as db:
            db.execute(
                text(
                    "INSERT INTO source_system (code, name, source_type) "
                    "VALUES ('owner_migration', 'Owner migration', 'api')"
                )
            )
        command.upgrade(config, "head")
        columns = {
            column["name"]: column
            for column in inspect(engine).get_columns("source_system")
        }
        assert columns["application_owner_id"]["nullable"]
        with engine.begin() as db:
            assert (
                db.scalar(
                    text(
                        "SELECT application_owner_id FROM source_system WHERE code='owner_migration'"
                    )
                )
                is None
            )
            user_id = db.execute(
                text(
                    "INSERT INTO users (username, password, email) "
                    "VALUES ('owner_migration', 'unused', 'owner@example.com') RETURNING id"
                )
            ).scalar_one()
            db.execute(
                text(
                    "UPDATE source_system SET application_owner_id=:owner "
                    "WHERE code='owner_migration'"
                ),
                {"owner": user_id},
            )
            assert (
                db.scalar(
                    text(
                        "SELECT application_owner_id FROM source_system WHERE code='owner_migration'"
                    )
                )
                == user_id
            )
            db.execute(text("DELETE FROM users WHERE id=:owner"), {"owner": user_id})
            assert (
                db.scalar(
                    text(
                        "SELECT application_owner_id FROM source_system WHERE code='owner_migration'"
                    )
                )
                is None
            )
        with pytest.raises(IntegrityError), engine.begin() as db:
            db.execute(
                text(
                    "UPDATE source_system SET application_owner_id=2147483647 "
                    "WHERE code='owner_migration'"
                )
            )
        command.upgrade(config, "head")
        with engine.connect() as db:
            assert (
                db.scalar(
                    text(
                        "SELECT COUNT(*) FROM source_system WHERE code='owner_migration'"
                    )
                )
                == 1
            )
    finally:
        command.upgrade(config, "head")
        with engine.begin() as db:
            db.execute(text("DELETE FROM source_system WHERE code='owner_migration'"))
            db.execute(text("DELETE FROM users WHERE username='owner_migration'"))
