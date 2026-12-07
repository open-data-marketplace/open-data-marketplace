"""Native column definitions survive widening without losing typed values or settings."""

import json

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.assets.attribute_service import apply_attribute_values
from app.assets.default_metamodel import seed_default_metamodel
from app.assets.model import Asset, AssetAttributeType, AssetType
from tests.conftest import isolated_catalogue

NATIVE_TYPE = """
    SELECT definition.id
    FROM asset_attribute_type AS definition
    JOIN asset_type AS kind ON kind.id = definition.asset_type_id
    WHERE kind.code = 'column' AND definition.code = 'native_type'
"""


@pytest.mark.parametrize("long_default", [False, True])
def test_native_type_accepts_long_source_values_and_refuses_lossy_downgrade(
    long_default: bool,
) -> None:
    # The same typed writer used by scans must preserve nested source definitions beyond 1000 characters.
    native_type = "STRUCT<" + ",".join(f"field_{i}:STRING" for i in range(200)) + ">"
    with isolated_catalogue("_long_native_type_test") as (engine, config):
        with Session(engine) as session:
            definition = session.scalar(
                select(AssetAttributeType)
                .join(AssetType, AssetType.id == AssetAttributeType.asset_type_id)
                .where(
                    AssetType.code == "column",
                    AssetAttributeType.code == "native_type",
                )
            )
            assert definition is not None
            definition_id = definition.id
            asset = Asset(asset_type_id=definition.asset_type_id, name="nested_column")
            session.add(asset)
            session.flush()
            assert apply_attribute_values(asset, {"native_type": native_type}, session)
            session.commit()
        with engine.begin() as connection:
            assert (
                connection.scalar(text("SELECT value_text FROM asset_attribute_value"))
                == native_type
            )
            if long_default:
                # Defaults also have to fit an older metamodel, even after long source values are removed.
                connection.execute(text("DELETE FROM asset_attribute_value"))
                connection.execute(
                    text("""
                        UPDATE asset_attribute_type SET default_value=CAST(:value AS jsonb)
                        WHERE id=:id
                    """),
                    {"id": definition_id, "value": json.dumps([native_type])},
                )
        with pytest.raises(RuntimeError, match="Cannot downgrade the baseline"):
            command.downgrade(config, "base")
        with engine.connect() as connection:
            assert (
                connection.scalar(text("SELECT version_num FROM alembic_version"))
                == ScriptDirectory.from_config(config).get_current_head()
            )
            assert (
                connection.scalar(
                    text("SELECT data_type FROM asset_attribute_type WHERE id=:id"),
                    {"id": definition_id},
                )
                == "text"
            )


def test_native_type_upgrade_preserves_other_admin_types_and_runtime_restoration() -> (
    None
):
    # Non-string customizations survive migration; restoring a removed standard definition enables long types.
    with isolated_catalogue("_custom_native_type_test", migrate=False) as (
        engine,
        config,
    ):
        command.upgrade(config, "head")
        with engine.begin() as connection:
            definition_id = connection.scalar(text(NATIVE_TYPE))
            connection.execute(
                text("UPDATE asset_attribute_type SET data_type='json' WHERE id=:id"),
                {"id": definition_id},
            )
        with engine.begin() as connection:
            assert (
                connection.scalar(
                    text("SELECT data_type FROM asset_attribute_type WHERE id=:id"),
                    {"id": definition_id},
                )
                == "json"
            )
            connection.execute(
                text("DELETE FROM asset_attribute_type WHERE id=:id"),
                {"id": definition_id},
            )
            seed_default_metamodel(connection)
        # Today's ORM uses the current column names rather than this historical migration's schema.
        command.upgrade(config, "head")
        with Session(engine) as session:
            definition = session.get(
                AssetAttributeType, session.scalar(text(NATIVE_TYPE))
            )
            assert definition is not None
            asset = Asset(asset_type_id=definition.asset_type_id, name="restored")
            session.add(asset)
            session.flush()
            assert apply_attribute_values(
                asset,
                {"native_type": "STRUCT<" + "a:STRING," * 200 + "z:INT>"},
                session,
            )
