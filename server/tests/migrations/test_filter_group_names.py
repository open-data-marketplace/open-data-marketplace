"""Filter Group renaming preserves retained records and database protections."""

from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.source_systems.filter_group_model import FilterGroup
from app.source_systems.model import SourceSystem
from app.users.model import User


def test_filter_group_rename_preserves_data_and_round_trips(migration_catalogue):
    # Seed yesterday's schema with connected group, policy, member and excluded Asset.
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
            .values(
                code=uuid4().hex, name="Retained source", source_type="unity_catalog"
            )
            .returning(SourceSystem.id)
        )
        parameters = {"actor": actor, "source": source, "key": key}
        group = db.scalar(
            text(
                "INSERT INTO source_filter_group(source_system_id,name,source_rule_key,author_id) "
                "VALUES (:source,'Bank filters',:key,:actor) RETURNING id"
            ),
            parameters,
        )
        parameters["group"] = group
        member = db.scalar(
            text(
                "INSERT INTO source_filter_group_member(source_system_id,group_id,user_id,author_id) "
                "VALUES (:source,:group,:actor,:actor) RETURNING id"
            ),
            parameters,
        )
        policy = db.scalar(
            text(
                "INSERT INTO source_filter_group_policy(source_system_id,group_id,version,group_revision,settings,author_id,status) "
                "VALUES (:source,:group,1,1,'{\"scope_rules\":[]}'::jsonb,:actor,'published') RETURNING id"
            ),
            parameters,
        )
        parameters["policy"] = policy
        db.execute(
            text(
                "UPDATE source_filter_group SET active_policy_id=:policy WHERE id=:group"
            ),
            parameters,
        )
        asset = db.scalar(
            text(
                "INSERT INTO asset(name,asset_type_id,source_system_id,filter_group_id,filter_group_policy_id,filter_group_rule_index,scan_eligible) "
                "VALUES ('Retained table',(SELECT id FROM asset_type WHERE code='table'),:source,:group,:policy,0,false) RETURNING id"
            ),
            parameters,
        )
        before = db.execute(
            text(
                "SELECT id,source_system_id,name,active_policy_id,created_at,updated_at FROM source_filter_group WHERE id=:group"
            ),
            parameters,
        ).one()
    command.upgrade(config, "head")
    command.check(config)
    with engine.begin() as db:
        after = db.execute(
            text(
                "SELECT id,source_system_id,name,active_policy_id,created_at,updated_at FROM source_filter_group WHERE id=:group"
            ),
            parameters,
        ).one()
        assert after == before
        assert (
            db.scalar(
                text("SELECT group_id FROM source_filter_group_member WHERE id=:id"),
                {"id": member},
            )
            == group
        )
        assert db.execute(
            text(
                "SELECT filter_group_id,filter_group_policy_id,filter_group_rule_index,scan_eligible,status::text FROM asset WHERE id=:id"
            ),
            {"id": asset},
        ).one() == (group, policy, 0, False, "active")
        # Published versions remain immutable and current inclusions remain uniquely reserved.
        with pytest.raises(DBAPIError, match="immutable"), db.begin_nested():
            db.execute(
                text(
                    "UPDATE source_filter_group_policy SET settings='{}'::jsonb WHERE id=:policy"
                ),
                parameters,
            )
        with pytest.raises(IntegrityError), db.begin_nested():
            db.execute(
                text(
                    "INSERT INTO source_filter_group(source_system_id,name,source_rule_key,author_id) "
                    "VALUES (:source,'Duplicate filters',:key,:actor)"
                ),
                parameters,
            )
        # New rows still receive an ID and update timestamps without application-side defaults.
        parameters["key"] = str(uuid4())
        new_id = db.scalar(
            text(
                "INSERT INTO source_filter_group(source_system_id,name,source_rule_key,author_id) "
                "VALUES (:source,'New filters',:key,:actor) RETURNING id"
            ),
            parameters,
        )
        assert new_id > group
        with (
            pytest.raises(DBAPIError, match="published same-group policy"),
            db.begin_nested(),
        ):
            db.execute(
                text(
                    "UPDATE source_filter_group SET active_policy_id=:policy WHERE id=:id"
                ),
                {**parameters, "id": new_id},
            )
        db.execute(
            text("UPDATE source_filter_group SET name='Updated filters' WHERE id=:id"),
            {"id": new_id},
        )
        assert db.scalar(
            text(
                "SELECT updated_at > created_at FROM source_filter_group WHERE id=:id"
            ),
            {"id": new_id},
        )
    assert FilterGroup.__tablename__ in inspect(engine).get_table_names()
    assert "source_mapping_group" not in inspect(engine).get_table_names()
