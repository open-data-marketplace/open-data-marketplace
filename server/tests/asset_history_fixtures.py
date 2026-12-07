"""Scoped cleanup of immutable Asset history in disposable PostgreSQL fixtures only."""

from collections.abc import Sequence

from sqlalchemy import Connection, delete

from app.assets.history_model import AssetHistory
from app.assets.model import Asset


def delete_test_asset_history(connection: Connection, asset_ids: Sequence[int]) -> None:
    # Test cleanup is operator maintenance, never a production history-retention exception.
    if connection.dialect.name != "postgresql":
        raise RuntimeError("Asset fixture cleanup requires PostgreSQL")
    database, schema = connection.exec_driver_sql(
        "SELECT current_database(), current_schema()"
    ).one()
    if not database.endswith("_test"):
        raise RuntimeError("Asset fixture cleanup requires an isolated *_test database")
    if not schema.startswith("marketplace_fixture_") or len(schema) != 52:
        raise RuntimeError(
            "Asset fixture cleanup requires a fixture-owned unique schema"
        )
    if not asset_ids:
        return
    table = (
        connection.dialect.identifier_preparer.quote_identifier(schema)
        + ".asset_history"
    )
    # Transactional DDL inside a savepoint restores the guard even if cleanup fails.
    with connection.begin_nested():
        connection.exec_driver_sql(
            f"ALTER TABLE {table} DISABLE TRIGGER asset_history_immutable"
        )
        connection.execute(
            delete(AssetHistory.__table__).where(AssetHistory.asset_id.in_(asset_ids))
        )
        connection.exec_driver_sql(
            f"ALTER TABLE {table} ENABLE TRIGGER asset_history_immutable"
        )


def delete_test_assets(connection: Connection, asset_ids: Sequence[int]) -> None:
    # Physical fixture disposal is scoped maintenance, not a semantic application mutation.
    delete_test_asset_history(connection, asset_ids)
    if asset_ids:
        connection.execute(delete(Asset.__table__).where(Asset.id.in_(asset_ids)))
