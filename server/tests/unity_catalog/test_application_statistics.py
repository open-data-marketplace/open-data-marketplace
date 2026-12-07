"""Fresh inventory statistics improve lookup plans without changing accepted Asset writes."""

import pytest
from sqlalchemy import event, text
from sqlalchemy.exc import DBAPIError

from app.unity_catalog.sync.application import refresh_initial_inventory_statistics
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


def test_fresh_inventory_refresh_is_bounded_and_preserves_rows(world):
    # The first large import refreshes an empty estimate once; subsequent batches reuse that estimate.
    db = world[0]
    db.execute(
        text(
            "CREATE TEMP TABLE asset (id int, source_system_id int, external_id text, external_qualified_name text, asset_type_id int, origin text, status text)"
        )
    )
    db.connection().execute(
        text(
            "INSERT INTO asset SELECT n,1,n::text,n::text,1,'discovered','active' FROM generate_series(1,1485) n"
        )
    )
    statements = []

    def capture(_conn, _cursor, statement, _parameters, _context, _many):
        # Observe maintenance and its guard without retaining any provider values.
        statements.append(statement)

    connection = db.connection()
    event.listen(connection, "before_cursor_execute", capture)
    try:
        refresh_initial_inventory_statistics(db, 999)
        assert not statements
        refresh_initial_inventory_statistics(db, 1485)
        refresh_initial_inventory_statistics(db, 1985)
        assert sum(statement.startswith("ANALYZE") for statement in statements) == 1
        assert db.scalar(text("SELECT count(*) FROM asset")) == 1485
        assert (
            db.scalar(
                text("SELECT reltuples FROM pg_class WHERE oid='asset'::regclass")
            )
            == 1485
        )
    finally:
        event.remove(connection, "before_cursor_execute", capture)
        db.connection().execute(text("DROP TABLE asset"))
        db.commit()


@pytest.mark.parametrize("code", ["57014", "55P03", "42501"])
def test_maintenance_failure_preserves_transaction_and_only_defers_timeouts(
    world, monkeypatch, code
):
    # A maintenance timeout cannot skip identity validation or poison the enclosing application transaction.
    db = world[0]
    original_execute = db.execute

    class ProviderError(Exception):
        # Synthetic driver codes distinguish optional contention from genuine configuration defects.
        sqlstate = code

    def execute(statement, *args, **kwargs):
        # Fail only the maintenance operation; its guard still uses a real PostgreSQL transaction.
        if str(statement).startswith("ANALYZE"):
            if code == "57014":
                # PostgreSQL itself aborts this savepoint, proving the surrounding scan transaction remains usable.
                original_execute(text("SET LOCAL statement_timeout='1ms'"))
                return original_execute(text("SELECT pg_sleep(0.01)"))
            raise DBAPIError(str(statement), {}, ProviderError())
        return original_execute(statement, *args, **kwargs)

    monkeypatch.setattr(db, "scalar", lambda *args, **kwargs: -1)
    monkeypatch.setattr(db, "execute", execute)
    if code == "42501":
        with pytest.raises(DBAPIError):
            refresh_initial_inventory_statistics(db, 1485)
    else:
        refresh_initial_inventory_statistics(db, 1485)
    assert original_execute(text("SELECT 1")).scalar_one() == 1
