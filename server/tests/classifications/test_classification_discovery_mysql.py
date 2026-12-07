"""Compare SQL discovery with authoritative individual resolution on isolated PostgreSQL."""

import pytest
from sqlalchemy import event

from app.assets.model import Asset, AssetRelationship
from app.core.database.session import engine
from app.data_products.model import DataProductBusinessTerm
from tests.classifications.test_classification_api_mysql import (
    Graph,
    assign,
    effective,
    tag,
)
from tests.classifications.test_classification_api_mysql import graph as graph_fixture
from tests.tags.test_tags_api_mysql import world as world_fixture

graph = graph_fixture
world = world_fixture
pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires migrated isolated PostgreSQL ending in _test",
)
BASE = "/api/classifications"
KINDS = {
    "DATA_ASSET": "data_asset",
    "DATA_PRODUCT": "data_product",
    "CRITICAL_DATA_ELEMENT": "critical_data_element",
    "TAG": "tag",
}


def discovery(graph: Graph, code="CONFIDENTIAL", **params):
    # All modes use the same read-only HTTP contract and ordinary authenticated read authority.
    response = graph.world.client.get(f"{BASE}/{code}/entities", params=params)
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize(
    "source,linked",
    [
        ("database", None),
        ("table", None),
        ("cde", None),
        ("product", None),
        ("tag", "database"),
        ("tag", "table"),
        ("tag", "cde"),
        ("tag", "product"),
    ],
)
def test_sql_effective_membership_matches_existing_engine(graph: Graph, source, linked):
    # Each of the five rules, including transitive Tag paths, must produce exactly the existing levels.
    if linked:
        tag(graph, linked)
    assign(graph, source)
    expected = {
        key
        for key in graph.refs
        if effective(graph, key)["effective_classification"]["code"] == "CONFIDENTIAL"
    }
    actual = set()
    for kind, entity in KINDS.items():
        page = discovery(graph, entity_type=entity, limit=100)
        for key, reference in graph.refs.items():
            if reference["target_type"] == kind and any(
                item["id"] == reference["target_id"] for item in page["results"]
            ):
                actual.add(key)
    assert actual == expected


def test_highest_wins_and_direct_mode_is_explicit(graph: Graph):
    # A directly Internal table belongs to Confidential effective results when its database is higher.
    assign(graph, "database")
    assign(graph, "table", "INTERNAL")
    assign(graph, "column", "HIGHLY_CONFIDENTIAL")
    assert discovery(graph, "INTERNAL")["total"] == 0
    direct = discovery(graph, "INTERNAL", mode="direct")
    assert direct["total"] == 1
    assert direct["results"][0]["id"] == graph.refs["table"]["target_id"]
    assert direct["results"][0]["effective_classification"] == "CONFIDENTIAL"
    assert direct["results"][0]["direct_classification"] == "INTERNAL"
    high = discovery(graph, "HIGHLY_CONFIDENTIAL")
    assert high["total"] == 1
    assert high["results"][0]["id"] == graph.refs["column"]["target_id"]
    assert graph.refs["column"]["target_id"] not in [
        row["id"] for row in discovery(graph, entity_type="data_asset")["results"]
    ]


def test_duplicate_paths_statistics_and_origin_filters(graph: Graph):
    # Product and CDE paths share Assets; neither effective totals nor origin filters count paths.
    tag(graph, "product")
    tag(graph, "cde")
    assign(graph, "tag")
    page = discovery(graph)
    assert page["total"] == 6
    assert page["counts"]["data_assets"] == 3
    assert discovery(graph, classification_origin="inherited")["total"] == 5
    assert discovery(graph, classification_origin="direct")["total"] == 1
    stats = graph.world.client.get(f"{BASE}/statistics")
    assert stats.status_code == 200
    assert [row["code"] for row in stats.json()] == [
        "PUBLIC",
        "INTERNAL",
        "CONFIDENTIAL",
        "HIGHLY_CONFIDENTIAL",
    ]
    assert sum(row["effective_count"] for row in stats.json()) == 6
    assert discovery(graph, "PUBLIC")["total"] == 0


def test_filters_search_pagination_and_stable_order(graph: Graph):
    # Context follows actual Source System and ownership relationships, never inferred domain inheritance.
    source = graph.world.sources["Payments"]
    graph.assets["table"].source_system_id = source.id
    graph.assets["table"].name = "Customer_% Governance"
    graph.world.db.commit()
    assign(graph, "product")
    assign(graph, "cde")
    assert discovery(graph, search="Customer_%")["total"] == 1
    # Source context covers the output and both physical Columns, not just its Table.
    sourced = discovery(graph, source_system_ids=source.id)
    assert {row["id"] for row in sourced["results"]} == {
        graph.assets[key].id for key in ("table", "column", "sibling")
    }
    domain = discovery(graph, domain_ids=graph.world.domains[0].id)
    assert (
        domain["counts"]["data_assets"] == 3
        and domain["counts"]["critical_data_elements"] == 1
    )
    assert (
        discovery(graph, owner_ids=graph.world.users["admin"].id)["counts"][
            "data_products"
        ]
        == 1
    )
    assert discovery(graph, asset_types="column")["total"] == 2
    first = discovery(graph, entity_type="data_asset", limit=1, sort="name-asc")
    second = discovery(
        graph, entity_type="data_asset", offset=1, limit=1, sort="name-asc"
    )
    assert first["total"] == second["total"] == 3
    assert first["results"][0]["id"] != second["results"][0]["id"]
    assert first == discovery(graph, entity_type="data_asset", limit=1, sort="name-asc")


def test_private_entities_and_facets_are_not_disclosed(graph: Graph):
    # Hidden origins still restrict readable Assets; their own name/domain/owner never enters discovery counts or facets.
    assign(graph, "private", "HIGHLY_CONFIDENTIAL")
    graph.world.actor = graph.world.users["reader"]
    page = discovery(graph, "HIGHLY_CONFIDENTIAL")
    assert page["total"] == 0 and page["facets"]["domains"] == []
    stats = graph.world.client.get(f"{BASE}/statistics").json()
    assert (
        next(row for row in stats if row["code"] == "HIGHLY_CONFIDENTIAL")[
            "effective_count"
        ]
        == 0
    )
    graph.world.db.add(
        DataProductBusinessTerm(
            data_product_id=graph.world.targets[0]["data_product"],
            business_term_id=graph.world.targets[1]["business_term"],
            state="published",
            created_by_user_id=graph.world.users["admin"].id,
            updated_by_user_id=graph.world.users["admin"].id,
        )
    )
    graph.world.db.commit()
    inherited = discovery(graph, "HIGHLY_CONFIDENTIAL")
    assert (
        inherited["total"] == 3 and inherited["counts"]["critical_data_elements"] == 0
    )
    # A readable output exposes only its own Source domain, never the private classification origin.
    assert inherited["facets"]["domains"] == [
        {
            "id": graph.world.domains[0].id,
            "label": graph.world.domains[0].name,
            "count": 3,
        }
    ]
    assert all(row["entity_type"] == "data_asset" for row in inherited["results"])
    assert (
        graph.world.client.post(
            "/api/classification-assignments",
            json={**graph.refs["table"], "classification_id": 1},
        ).status_code
        == 403
    )


def test_archived_targets_and_relationship_changes_are_live(graph: Graph):
    # No materialized labels or background synchronization are required after a graph change.
    assign(graph, "product")
    assert discovery(graph, entity_type="data_asset")["total"] == 3
    graph.assets["column"].status = "archived"
    graph.world.db.commit()
    assert discovery(graph, entity_type="data_asset")["total"] == 2
    graph.world.db.delete(graph.product_link)
    graph.world.db.commit()
    assert discovery(graph, entity_type="data_asset")["total"] == 0


def test_statistics_count_visible_identities_without_search_summaries(graph: Graph):
    # Mixed ranks, private origins and archived Assets must count like discovery without scanning catalogue text.
    assign(graph, "product")
    assign(graph, "column", "HIGHLY_CONFIDENTIAL")
    assign(graph, "private", "INTERNAL")
    graph.assets["column"].status = "archived"
    graph.world.db.commit()
    graph.world.actor = graph.world.users["reader"]
    queries = []
    connection = graph.world.db.connection()

    def capture(_connection, _cursor, statement, _parameters, _context, _many):
        # Record actual statistics SQL so a future reuse of expensive Search projections is caught.
        queries.append(statement)

    event.listen(connection, "before_cursor_execute", capture)
    try:
        response = graph.world.client.get(f"{BASE}/statistics")
    finally:
        event.remove(connection, "before_cursor_execute", capture)
    assert response.status_code == 200, response.text
    assert not any("marketplace_search_key" in query for query in queries)
    for level in response.json():
        assert level["effective_count"] == discovery(graph, level["code"])["total"]
    assert sum(level["effective_count"] for level in response.json()) == 3


def test_discovery_validation_and_unknown_reference(graph: Graph):
    # Unknown definitions have no invented Unclassified page and unsupported content cannot enter the query.
    client = graph.world.client
    assert client.get(f"{BASE}/UNCLASSIFIED/entities").status_code == 404
    assert (
        client.get(
            f"{BASE}/confidential/entities", params={"entity_type": "business_term"}
        ).status_code
        == 422
    )
    assert (
        client.get(f"{BASE}/confidential/entities", params={"limit": 101}).status_code
        == 422
    )
    assert (
        client.get(
            f"{BASE}/confidential/entities", params={"mode": "override"}
        ).status_code
        == 422
    )


def test_discovery_query_count_does_not_grow_with_page_size(
    graph: Graph, record_property
):
    # Larger pages use one SQL closure and fixed aggregate/facet queries, not per-Asset resolution calls.
    db = graph.world.db
    contains_id = graph.containment[-1].relationship_type_id
    rows = [
        Asset(
            name=f"discovery-column-{index}",
            asset_type_id=graph.assets["column"].asset_type_id,
            origin="manual",
        )
        for index in range(25)
    ]
    db.add_all(rows)
    db.flush()
    db.add_all(
        [
            AssetRelationship(
                source_asset_id=graph.assets["table"].id,
                target_asset_id=row.id,
                relationship_type_id=contains_id,
            )
            for row in rows
        ]
    )
    db.commit()
    assign(graph, "database")
    measured = []
    connection = db.connection()
    for size in (10, 25):
        queries = []

        def count(
            _connection, _cursor, statement, _parameters, _context, _many, batch=queries
        ):
            # Track database work rather than assuming a batch response implies efficient persistence.
            if statement.lstrip().upper().startswith(("SELECT", "WITH")):
                batch.append(statement)

        event.listen(connection, "before_cursor_execute", count)
        try:
            result = discovery(graph, entity_type="data_asset", limit=size)
            assert len(result["results"]) == size
            measured.append(len(queries))
        finally:
            event.remove(connection, "before_cursor_execute", count)
    assert measured[0] == measured[1] and 0 < measured[0] <= 9
    record_property("discovery_read_queries_10_25", str(measured))
