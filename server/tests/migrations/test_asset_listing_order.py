"""The fresh baseline includes the eligible Asset ordering access path."""

from sqlalchemy import text


def test_order_index_retains_predicate_and_name_collation(migration_catalogue):
    # The ordering index must exclude ineligible Assets without changing name comparison.
    engine, _config = migration_catalogue
    with engine.connect() as db:
        assert db.scalar(
            text(
                "SELECT indisvalid FROM pg_index WHERE indexrelid=to_regclass('ix_asset_eligible_name_id')"
            )
        )
        assert "scan_eligible IS TRUE" in db.scalar(
            text(
                "SELECT pg_get_expr(indpred,indrelid) FROM pg_index WHERE indexrelid=to_regclass('ix_asset_eligible_name_id')"
            )
        )
        assert db.scalar(
            text(
                "SELECT indcollation[0]=(SELECT attcollation FROM pg_attribute "
                "WHERE attrelid='asset'::regclass AND attname='name') "
                "FROM pg_index WHERE indexrelid=to_regclass('ix_asset_eligible_name_id')"
            )
        )
