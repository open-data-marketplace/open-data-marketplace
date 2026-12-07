"""Verify Marketplace retirement schema changes against an isolated PostgreSQL catalogue."""

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, text


def test_new_asset_is_not_retired_by_default(
    migration_catalogue: tuple[Engine, Config],
):
    engine, config = migration_catalogue
    with engine.begin() as connection:
        connection.execute(
            text("""
            INSERT INTO asset (asset_type_id, name)
            SELECT id, 'Existing Asset' FROM asset_type WHERE code = 'table'
        """)
        )
    with engine.begin() as connection:
        asset = connection.execute(
            text("""
            SELECT name, marketplace_retired_at FROM asset WHERE name = 'Existing Asset'
        """)
        ).one()
        assert asset.marketplace_retired_at is None
    command.check(config)
