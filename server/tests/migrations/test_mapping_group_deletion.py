"""Mapping group retirement preserves rows and releases only live inclusion connections."""

from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.source_systems.model import SourceSystem
from app.users.model import User
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark


def test_group_retirement_upgrade_and_round_trip(migration_catalogue):
    # Existing groups survive upgrade; only retired records release their name and source rule.
    engine, config = migration_catalogue
    key = str(uuid4())
    with engine.begin() as db:
        actor = db.scalar(
            User.__table__.insert()
            .values(username=uuid4().hex, password="unused", email="", role="admin")
            .returning(User.id)
        )
        source = db.scalar(
            SourceSystem.__table__.insert()
            .values(code=uuid4().hex, name=uuid4().hex, source_type="unity_catalog")
            .returning(SourceSystem.id)
        )
        group = db.scalar(
            text(
                "INSERT INTO source_filter_group(source_system_id,name,description,source_rule_key,author_id) VALUES (:source,'Banking','',:key,:actor) RETURNING id"
            ),
            {"source": source, "key": key, "actor": actor},
        )
    command.upgrade(config, "head")
    command.check(config)
    with engine.begin() as db:
        assert db.scalar(
            text("SELECT deleted_at IS NULL FROM source_filter_group WHERE id=:id"),
            {"id": group},
        )
        db.execute(
            text(
                "UPDATE source_filter_group SET deleted_at=timezone('UTC',clock_timestamp()), active=false WHERE id=:id"
            ),
            {"id": group},
        )
        values = {"source": source, "key": key, "actor": actor}
        db.execute(
            text(
                "INSERT INTO source_filter_group(source_system_id,name,description,source_rule_key,author_id) VALUES (:source,'Banking','',:key,:actor)"
            ),
            values,
        )
        with pytest.raises(IntegrityError), db.begin_nested():
            db.execute(
                text(
                    "INSERT INTO source_filter_group(source_system_id,name,description,source_rule_key,author_id) VALUES (:source,'Duplicate','',:key,:actor)"
                ),
                values,
            )
    with pytest.raises(RuntimeError, match="Cannot downgrade the baseline"):
        command.downgrade(config, "base")
    command.check(config)
