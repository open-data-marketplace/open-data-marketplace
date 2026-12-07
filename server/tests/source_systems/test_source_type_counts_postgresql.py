"""Source header totals retain exact visible membership before resolving type labels."""

import pytest
from fastapi import HTTPException
from sqlalchemy import event, text
from sqlalchemy.orm import Session

from app.authorization.agent_scope import scoped_agent_session
from app.authorization.principal import AgentPrincipal
from app.data_products.model import DataProduct, DataProductAsset
from app.source_systems.service import read_source_system_detail
from tests.assets.test_inventory_postgresql import inventory as inventory


def test_source_header_matches_independent_grouped_counts(inventory):
    # The former code grouping remains the oracle, including retained missing/archived Assets.
    with Session(inventory) as db:
        expected = dict(
            db.execute(
                text(
                    "SELECT t.code,count(a.id)FROM asset a JOIN asset_type t ON t.id=a.asset_type_id "
                    "WHERE a.source_system_id=1 AND a.scan_eligible IS TRUE GROUP BY t.code"
                )
            ).all()
        )
        result = read_source_system_detail(1, db, include_relationship_count=False)
        assert result.asset_count == sum(expected.values())
        actual = result.asset_counts.model_dump(by_alias=True)
        # The public technical breakdown has a fixed set of fields; other kinds still contribute to asset_count.
        assert actual == {code: expected.get(code, 0) for code in actual}
        assert expected.get("file", 0) > 0


def test_source_type_labels_join_after_eligible_aggregation(inventory):
    # Type-code collation work belongs to the small result, never each retained Asset row.
    statements = []

    def capture(_db, _cursor, statement, _params, _context, _many):
        # Record shapes without values or credentials.
        statements.append(statement)

    event.listen(inventory, "before_cursor_execute", capture)
    try:
        with Session(inventory) as db:
            read_source_system_detail(1, db, include_relationship_count=False)
    finally:
        event.remove(inventory, "before_cursor_execute", capture)
    counted = next(s for s in statements if "GROUP BY asset.asset_type_id" in s)
    assert "asset.scan_eligible IS true" in counted
    assert "GROUP BY asset_type.code" not in counted


def test_agent_membership_is_applied_before_source_type_counts(inventory):
    # A header cannot disclose totals outside live Product membership.
    with Session(inventory) as db:
        product = DataProduct(
            name="Scoped source counts",
            definition="Isolated membership fixture",
            type="subject-oriented",
            update_frequency="daily",
            domain_id=1,
            data_product_owner_id=1,
            certification_status=False,
        )
        db.add(product)
        db.flush()
        db.add(DataProductAsset(data_product_id=product.id, asset_id=501))
        db.commit()
        identifier = product.id
    principal = AgentPrincipal(1, 1, "Scoped counts", 1, "reader", frozenset())
    with Session(inventory) as db, scoped_agent_session(db, principal):
        assert (
            read_source_system_detail(
                1, db, include_relationship_count=False
            ).asset_count
            == 1
        )
    with Session(inventory) as db:
        link = db.query(DataProductAsset).filter_by(data_product_id=identifier).one()
        db.delete(link)
        db.commit()
    with Session(inventory) as db, scoped_agent_session(db, principal):
        with pytest.raises(HTTPException) as error:
            read_source_system_detail(1, db, include_relationship_count=False)
        assert error.value.status_code == 404
