"""The measured Asset index is transactional, model-aligned and data-preserving."""

from alembic import command
from sqlalchemy import text
from sqlalchemy.schema import CreateIndex

from app.assets.model import Asset


def test_baseline_search_index_matches_model_and_preserves_assets(
    migration_catalogue,
):
    # The consolidated baseline installs the index alongside the retained Asset schema.
    isolated, config = migration_catalogue
    with isolated.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO asset(asset_type_id,name,description) "
                "SELECT id,'Retained Café 100%_','Preserved inventory' FROM asset_type WHERE code='table'"
            )
        )
        before = connection.scalar(text("SELECT jsonb_agg(to_jsonb(asset)) FROM asset"))
        index = next(
            index
            for index in Asset.__table__.indexes
            if index.name == "ix_asset_inventory_search"
        )
        ddl = str(CreateIndex(index).compile(dialect=isolated.dialect))
        connection.exec_driver_sql(
            ddl.replace(
                "CREATE INDEX ix_asset_inventory_search",
                "CREATE INDEX inventory_probe",
                1,
            )
        )
        expressions = (
            connection.execute(
                text(
                    "SELECT pg_get_expr(indexprs,indrelid) FROM pg_index WHERE indexrelid "
                    "IN (to_regclass('ix_asset_inventory_search'),to_regclass('inventory_probe'))"
                )
            )
            .scalars()
            .all()
        )
        assert len(expressions) == 2 and expressions[0] == expressions[1]
        connection.exec_driver_sql("DROP INDEX inventory_probe")
        assert (
            connection.scalar(text("SELECT jsonb_agg(to_jsonb(asset)) FROM asset"))
            == before
        )
        assert connection.scalar(
            text(
                "SELECT indisvalid FROM pg_index WHERE indexrelid=to_regclass('ix_asset_inventory_search')"
            )
        )
    command.check(config)
