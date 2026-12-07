"""Exact eligible page membership, public authentication and ordered PostgreSQL access."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.orm import Session

from app.assets.router import router
from app.assets.schemas import AssetRead
from app.assets.service import list_assets
from app.authorization.agent_scope import scoped_agent_session
from app.authorization.principal import AgentPrincipal
from app.core.database.session import get_db
from app.core.security import create_session_token
from app.data_products.model import DataProduct, DataProductAsset
from tests.assets.test_inventory_postgresql import inventory as inventory


def oracle(db, filters, offset, limit, allowed=None):
    # Independent single-OR SQL preserves the old predicates and exact total, without the page helper or UNION implementation.
    predicates = ["a.scan_eligible IS TRUE"]
    params = {"offset": offset, "limit": limit}
    for key, column in (
        ("asset_type_ids", "asset_type_id"),
        ("statuses", "status::text"),
        ("source_system_ids", "source_system_id"),
        ("origins", "origin::text"),
    ):
        if filters.get(key):
            predicates.append(f"a.{column}=ANY(:{key})")
            params[key] = filters[key]
    if filters.get("source_types"):
        predicates.append(
            "a.source_system_id IN(SELECT id FROM source_system WHERE source_type=ANY(:families))"
        )
        params["families"] = filters["source_types"]
    if allowed is not None:
        predicates.append("a.id=ANY(:allowed)")
        params["allowed"] = allowed
    search = filters.get("search", "").strip()
    if search:
        params["pattern"] = (
            "%" + search.replace("/", "//").replace("%", "/%").replace("_", "/_") + "%"
        )
        predicates.append(
            "("
            + " OR ".join(
                f'marketplace_search_key(a.{column} COLLATE "C") COLLATE "C" '
                'LIKE marketplace_search_key(:pattern COLLATE "C") COLLATE "C" ESCAPE \'/\''
                for column in (
                    "name",
                    "display_name",
                    "description",
                    "external_qualified_name",
                )
            )
            + ")"
        )
    where = " AND ".join(predicates)
    count = db.scalar(text("SELECT count(*)FROM asset a WHERE " + where), params)
    # Internal identity/product-family columns are deliberately outside the public response contract.
    projection = ",".join("a." + name for name in AssetRead.model_fields)
    rows = db.execute(
        text(
            "SELECT "
            + projection
            + " FROM asset a WHERE "
            + where
            + " ORDER BY a.name,a.id LIMIT :limit OFFSET :offset"
        ),
        params,
    ).mappings()
    return count, [
        AssetRead.model_validate(dict(row)).model_dump(mode="json") for row in rows
    ]


def listed(db, filters, offset, limit):
    # Use the real service contract; absent filters and empty searches remain distinct from exclusions.
    return list_assets(
        db,
        asset_type_ids=filters.get("asset_type_ids"),
        statuses=filters.get("statuses"),
        source_system_ids=filters.get("source_system_ids"),
        source_types=filters.get("source_types"),
        origins=filters.get("origins"),
        search=filters.get("search", ""),
        offset=offset,
        limit=limit,
    )


@pytest.mark.parametrize(
    "filters,offset,limit",
    [
        ({}, 0, 10),
        ({}, 0, 1),
        ({}, 0, 100),
        ({}, 1000, 25),
        ({}, 4890, 100),
        ({}, 9000, 10),
        ({"source_system_ids": [1]}, 0, 10),
        ({"source_types": ["mysql", "postgresql"]}, 10, 25),
        ({"statuses": ["missing", "archived"]}, 0, 100),
        ({"origins": ["manual"]}, 0, 100),
        ({"source_system_ids": [99999]}, 0, 10),
        ({"search": "customer"}, 10, 25),
        ({"search": "cafe_asset_marker"}, 0, 10),
        ({"search": "CAFÉ"}, 0, 10),
        ({"search": "literal_100%/"}, 0, 10),
        ({"search": "id", "statuses": ["active"]}, 10, 25),
        ({"search": "missing-marker-zqx"}, 0, 10),
        (
            {"search": "customer", "source_system_ids": [1], "origins": ["discovered"]},
            0,
            10,
        ),
    ],
)
def test_exact_order_total_and_all_fields(inventory, filters, offset, limit):
    # Compare complete returned fields in one stable snapshot, not just aggregate counts.
    with Session(inventory) as db:
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
        expected_total, expected = oracle(db, filters, offset, limit)
        result = listed(db, filters, offset, limit)
        assert result.total == expected_total
        assert [row.model_dump(mode="json") for row in result.items] == expected
        assert len({row.id for row in result.items}) == len(result.items)


def test_page_hydration_uses_two_queries_without_domain_enrichment(inventory):
    # Stored assignment IDs are sufficient for AssetRead; no Domain join or lazy per-row read is needed.
    statements = []

    def collect(_db, _cursor, statement, _params, _context, _many):
        # Capture statement shape only; this test never records authentication/provider parameters.
        statements.append(statement)

    with Session(inventory) as db:
        event.listen(inventory, "before_cursor_execute", collect)
        try:
            result = listed(db, {}, 0, 10)
            assert result.total == 4900 and len(result.items) == 10
        finally:
            event.remove(inventory, "before_cursor_execute", collect)
    assert len(statements) == 2
    assert all("JOIN domain" not in statement for statement in statements)


def test_unicode_case_ties_and_absent_optional_values(inventory):
    # ICU-equal names retain separate identities in ID order; null provider/display fields stay null.
    with inventory.connect() as connection:
        transaction = connection.begin()
        for identifier, name in enumerate(
            [
                "Café_case_tie_π",
                "cafe_case_tie_π",
                "CAFÉ_case_tie_Π",
                "Café_case_tie_π",
            ],
            start=1,
        ):
            connection.execute(
                text(
                    "UPDATE asset SET name=:name,display_name=NULL,description=NULL,metadata_json=NULL WHERE id=:id"
                ),
                {"name": name, "id": identifier},
            )
        with Session(connection) as db:
            filters = {"search": "case_tie_π"}
            total, rows = oracle(db, filters, 0, 10)
            result = listed(db, filters, 0, 10)
            assert total == result.total == 4
            assert [row.id for row in result.items] == [1, 2, 3, 4]
            assert [row.model_dump(mode="json") for row in result.items] == rows
            assert all(row.metadata_json is None for row in result.items)
        transaction.rollback()


@pytest.mark.parametrize("mode", ["force_custom_plan", "force_generic_plan"])
def test_duplicate_names_use_complete_order_index(inventory, mode):
    # An equal-name population must not be scanned/sorted just to break ties for the first ten IDs.
    with inventory.begin() as db:
        db.execute(text("SET LOCAL plan_cache_mode=" + mode))
        db.execute(
            text(
                "PREPARE perf03_page(bigint,bigint) AS SELECT id,name FROM asset WHERE scan_eligible IS TRUE ORDER BY name,id LIMIT $1 OFFSET $2"
            )
        )
        try:
            plan = db.scalar(
                text("EXPLAIN(ANALYZE,BUFFERS,FORMAT JSON) EXECUTE perf03_page(10,0)")
            )
        finally:
            db.execute(text("DEALLOCATE perf03_page"))
    assert plan[0]["Plan"]["Node Type"] == "Limit"
    access = plan[0]["Plan"]["Plans"][0]
    assert access["Index Name"] == "ix_asset_eligible_name_id"
    assert access["Actual Rows"] == 10


@pytest.mark.parametrize(
    "actor,version,status",
    [(1, 0, 200), (2, 0, 200), (3, 0, 401), (4, 0, 401), (None, 0, 401)],
)
def test_authenticated_catalogue_contract(inventory, actor, version, status):
    # Human read visibility remains global for authenticated readers; contribution restrictions do not silently filter the catalogue.
    app = FastAPI()
    app.include_router(router)

    def session():
        # Every HTTP dependency stays within the migrated fixture schema.
        with Session(inventory) as db:
            yield db

    app.dependency_overrides[get_db] = session
    with TestClient(app) as client:
        if actor is not None:
            client.cookies.set(
                "marketplace_session",
                create_session_token(actor, session_version=version),
            )
        response = client.get("/assets?limit=10&offset=0")
    assert response.status_code == status
    if status == 200:
        with Session(inventory) as db:
            total, rows = oracle(db, {}, 0, 10)
        assert response.json() == {"items": rows, "total": total}


def test_agent_scope_is_applied_before_count_and_limit(inventory):
    # A selected leaf in another Asset domain remains visible only through its owning Product scope; ineligible leaves never leak.
    with Session(inventory) as db:
        product = DataProduct(
            name="Listing scope",
            definition="Owned fixture",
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
        principal = AgentPrincipal(1, 1, "Listing reader", 1, "reader", frozenset())
        with scoped_agent_session(db, principal):
            result = listed(db, {}, 0, 10)
        total, rows = oracle(db, {}, 0, 10, allowed=[501, 600])
        assert total == result.total == 1
        assert [row.model_dump(mode="json") for row in result.items] == rows
        assert result.items[0].id == 501
        db.rollback()


def test_unchanged_order_observes_committed_metadata_edit(inventory):
    # A concurrent supported field edit between count and page loading must survive and cannot duplicate page identities.
    with inventory.connect() as db:
        original = db.execute(
            text(
                "SELECT id,description FROM asset WHERE scan_eligible ORDER BY name,id LIMIT 1"
            )
        ).one()
    changed = False

    def edit(_db, _cursor, statement, _params, _context, _many):
        # The writer uses a separate transaction; the reader's ordinary READ COMMITTED page sees the committed description.
        nonlocal changed
        if not changed and "count(" in statement.lower() and "asset" in statement:
            changed = True
            with inventory.begin() as writer:
                writer.execute(
                    text(
                        "UPDATE asset SET description='Concurrent steward annotation' WHERE id=:id"
                    ),
                    {"id": original.id},
                )

    event.listen(inventory, "after_cursor_execute", edit)
    try:
        with Session(inventory) as db:
            result = listed(db, {}, 0, 10)
        assert changed and result.total == 4900
        assert len({row.id for row in result.items}) == 10
        assert result.items[0].id == original.id
        assert result.items[0].description == "Concurrent steward annotation"
    finally:
        event.remove(inventory, "after_cursor_execute", edit)
        with inventory.begin() as db:
            db.execute(
                text("UPDATE asset SET description=:value WHERE id=:id"),
                {"id": original.id, "value": original.description},
            )
