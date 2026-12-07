"""Exact search membership and count access remain correct across live target changes."""

import pytest
from sqlalchemy import event, text
from sqlalchemy.orm import Session

from app.authorization.agent_scope import scoped_agent_session
from app.authorization.principal import AgentPrincipal
from app.data_products.model import DataProduct, DataProductAsset
from tests.assets.test_inventory_postgresql import inventory as inventory
from tests.assets.test_listing_order_postgresql import listed, oracle


@pytest.mark.parametrize(
    "filters,offset,limit",
    [
        ({"search": "customer"}, 0, 10),
        ({"search": "customer"}, 50, 100),
        ({"search": "customer"}, 9000, 10),
        ({"search": "literal_100%/"}, 0, 10),
        ({"search": "CAFÉ"}, 0, 100),
        ({"search": "id"}, 1000, 25),
        ({"search": "missing-marker-zqx"}, 0, 10),
        ({"search": "customer", "statuses": ["missing", "archived"]}, 0, 10),
        ({"search": "customer", "source_system_ids": [1]}, 0, 100),
        ({"search": "customer", "origins": ["manual"]}, 0, 10),
        ({"search": "customer", "asset_type_ids": [1]}, 0, 10),
    ],
)
def test_shared_search_matches_independent_snapshot(inventory, filters, offset, limit):
    # A stable independent OR oracle checks full fields, totals and page order, including empty later pages.
    with Session(inventory) as db:
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
        total, expected = oracle(db, filters, offset, limit)
        result = listed(db, filters, offset, limit)
        assert result.total == total
        assert [row.model_dump(mode="json") for row in result.items] == expected
        assert len({row.id for row in result.items}) == len(result.items)


def test_count_marker_is_required_and_search_membership_is_shared(inventory):
    # Creation is a non-null schema contract; one search statement shares exact membership without a durable cache.
    statements = []

    def collect(_db, _cursor, statement, _params, _context, _many):
        # Capture shapes only, never authentication or provider parameter values.
        statements.append(statement)

    with inventory.connect() as db:
        assert db.scalar(
            text(
                "SELECT attnotnull FROM pg_attribute WHERE attrelid='asset'::regclass AND attname='created_at'"
            )
        )
    event.listen(inventory, "before_cursor_execute", collect)
    try:
        with Session(inventory) as db:
            assert listed(db, {}, 0, 10).total == 4900
            search = listed(db, {"search": "customer"}, 0, 10)
            assert search.total > 0
    finally:
        event.remove(inventory, "before_cursor_execute", collect)
    assert any("count(asset.created_at)" in statement for statement in statements)
    matched = [s for s in statements if "asset_search_matches" in s]
    assert len(matched) == 1
    assert "MATERIALIZED" in matched[0] and "UNION" not in matched[0]
    assert "JOIN domain" not in matched[0]


@pytest.mark.parametrize(
    "search,offset", [("source_date", 0), ("not-present-zqx", 0), ("source_date", 100)]
)
def test_restricted_search_and_empty_page_keep_exact_total(inventory, search, offset):
    # Authorization applies within membership, not after selecting arbitrary candidates; an empty page still carries its scoped total.
    with Session(inventory) as db:
        product = DataProduct(
            name="Search scope",
            definition="Test-owned membership",
            type="subject-oriented",
            update_frequency="daily",
            data_product_owner_id=1,
            domain_id=1,
            certification_status=False,
        )
        db.add(product)
        db.flush()
        db.add_all(
            [
                DataProductAsset(data_product_id=product.id, asset_id=i)
                for i in (501, 600)
            ]
        )
        db.flush()
        filters = {"search": search}
        total, expected = oracle(db, filters, offset, 10, allowed=[501, 600])
        principal = AgentPrincipal(1, 1, "Scoped search", 1, "reader", frozenset())
        with scoped_agent_session(db, principal):
            result = listed(db, filters, offset, 10)
        assert result.total == total
        assert [row.model_dump(mode="json") for row in result.items] == expected
        db.rollback()


def test_search_observes_committed_edit_before_statement(inventory):
    # A supported committed edit preceding the shared statement is visible; search cannot overwrite steward data.
    with inventory.connect() as db:
        row = db.execute(text("SELECT id,description FROM asset WHERE id=501")).one()
    changed = False

    def edit(_db, _cursor, statement, _params, _context, _many):
        # Use an independent writer before membership snapshot acquisition, preserving real PostgreSQL transaction behavior.
        nonlocal changed
        if not changed and "asset_search_matches" in statement:
            changed = True
            with inventory.begin() as writer:
                writer.execute(
                    text(
                        "UPDATE asset SET description='fresh_search_marker_zqx' WHERE id=:id"
                    ),
                    {"id": row.id},
                )

    event.listen(inventory, "before_cursor_execute", edit)
    try:
        with Session(inventory) as db:
            result = listed(db, {"search": "fresh_search_marker_zqx"}, 0, 10)
        assert changed and result.total == 1
        assert result.items[0].id == row.id
        assert result.items[0].description == "fresh_search_marker_zqx"
    finally:
        event.remove(inventory, "before_cursor_execute", edit)
        with inventory.begin() as db:
            db.execute(
                text("UPDATE asset SET description=:value WHERE id=:id"),
                {"id": row.id, "value": row.description},
            )


def test_new_request_scope_observes_membership_revocation(inventory):
    # Search evidence is request-local: revoking the selected Product leaf cannot leave reusable authorized matches.
    with Session(inventory) as db:
        product = DataProduct(
            name="Revocable search",
            definition="Test-owned membership",
            type="subject-oriented",
            update_frequency="daily",
            data_product_owner_id=1,
            domain_id=1,
            certification_status=False,
        )
        db.add(product)
        db.flush()
        link = DataProductAsset(data_product_id=product.id, asset_id=501)
        db.add(link)
        db.flush()
        principal = AgentPrincipal(1, 1, "Scoped search", 1, "reader", frozenset())
        with scoped_agent_session(db, principal):
            before = listed(db, {"search": "source_date"}, 0, 10)
        assert before.total == 1 and before.items[0].id == 501
        db.delete(link)
        db.flush()
        with scoped_agent_session(db, principal):
            after = listed(db, {"search": "source_date"}, 0, 10)
        assert after.total == 0 and after.items == []
        db.rollback()
