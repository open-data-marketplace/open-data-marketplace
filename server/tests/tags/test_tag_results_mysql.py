"""Tag discovery uses the shared search engine without exposing private catalogues."""

import pytest
from sqlalchemy import event

from app.business_terms.models.term import BusinessTerm
from app.core.database.session import engine
from app.tags.models import TagAssignment
from tests.tags.test_tags_api_mysql import World
from tests.tags.test_tags_api_mysql import world as tags_world

world = tags_world

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL ending in _test",
)


def assigned(world: World) -> str:
    # Include public, private and stale identities to exercise filtering before counts.
    for targets in world.targets:
        for kind, identifier in targets.items():
            if kind == "data_asset" and targets is world.targets[2]:
                continue
            world.db.add(
                TagAssignment(
                    tag_id=world.tags[0].id, entity_type=kind, entity_id=identifier
                )
            )
    world.db.add(
        TagAssignment(
            tag_id=world.tags[0].id,
            entity_type="data_product",
            entity_id=9223372036854775800,
        )
    )
    world.db.commit()
    return f"/api/tags/{world.tags[0].id}/results"


def test_all_types_authorization_previews_counts_and_facets(tags_world: World) -> None:
    # Private Glossary content disappears from every observable part of the response.
    w = tags_world
    url = assigned(w)
    w.actor = w.users["reader"]
    response = w.client.get(url)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["counts"] == dict(
        data_assets=2,
        data_products=3,
        business_terms=2,
        critical_data_elements=0,
        use_cases=3,
        glossaries=2,
        domains=0,
        users=0,
        logical_data_models=0,
        logical_entities=0,
        logical_attributes=0,
        business_rules=0,
    )
    assert data["total"] == 12
    assert {item["entity_type"] for item in data["results"]} == set(w.targets[0])
    assert not any(
        item["id"] == w.targets[1][kind] and item["entity_type"] == kind
        for kind in ("glossary", "business_term")
        for item in data["results"]
    )
    w.actor = w.users["admin"]
    assert w.client.get(url).json()["total"] == 14


@pytest.mark.parametrize(
    "kind", ["data_asset", "data_product", "business_term", "use_case", "glossary"]
)
def test_type_pagination_order_and_navigation_metadata(
    tags_world: World, kind: str
) -> None:
    # A bounded page carries the same shared result metadata as ordinary search.
    w = tags_world
    url = assigned(w)
    one = w.client.get(url, params=dict(entity_type=kind, limit=1)).json()
    two = w.client.get(url, params=dict(entity_type=kind, limit=1, offset=1)).json()
    assert len(one["results"]) == len(two["results"]) == 1
    assert one["results"][0]["id"] > two["results"][0]["id"]
    assert one["results"][0]["entity_type"] == kind
    assert one["total"] == (2 if kind == "data_asset" else 3)
    assert one["results"][0]["updated_at"] is not None


def test_domain_source_owner_and_content_filters(tags_world: World) -> None:
    # Asset domain ownership follows its Source System while Business Terms follow their Glossary.
    w = tags_world
    url = assigned(w)
    data = w.client.get(url, params={"domain_ids": w.domains[0].id}).json()
    assert data["total"] == 6  # Two source-system Assets plus four catalogue entities.
    data = w.client.get(
        url, params={"source_system_ids": w.sources["Payments"].id}
    ).json()
    assert data["total"] == 1
    assert data["results"][0]["source_system_name"] == w.sources["Payments"].name
    data = w.client.get(url, params={"owner_ids": w.users["reader"].id}).json()
    assert data["total"] == 0
    data = w.client.get(url, params={"content_types": "data_product"}).json()
    assert data["total"] == 3
    assert all(item["entity_type"] == "data_product" for item in data["results"])
    assert not data["facets"]["source_systems"]
    combined = w.client.get(
        url,
        params={
            "source_system_ids": w.sources["Payments"].id,
            "owner_ids": w.users["admin"].id,
        },
    )
    assert combined.status_code == 200
    assert combined.json()["total"] == 0


def test_no_private_facet_leakage_or_deleted_targets(tags_world: World) -> None:
    # A tag used only on inaccessible content has no names, totals or facet values to disclose.
    w = tags_world
    for kind in ("glossary", "business_term"):
        w.db.add(
            TagAssignment(
                tag_id=w.tags[0].id, entity_type=kind, entity_id=w.targets[1][kind]
            )
        )
    w.db.commit()
    w.actor = w.users["reader"]
    data = w.client.get(f"/api/tags/{w.tags[0].id}/results").json()
    assert data["total"] == 0
    assert not data["results"]
    assert all(not facet for facet in data["facets"].values())
    w.actor = w.users["admin"]
    term = w.db.get(BusinessTerm, w.targets[1]["business_term"])
    assert term is not None
    term.archived = True
    w.db.commit()
    assert w.client.get(f"/api/tags/{w.tags[0].id}/results").json()["total"] == 1


def test_inactive_unknown_invalid_and_archived_assets(tags_world: World) -> None:
    # Inactive definitions retain accessible history; archived Assets do not reappear through stale links.
    w = tags_world
    url = assigned(w)
    w.tags[0].is_active = False
    w.assets["Payments"].status = "archived"
    w.db.commit()
    assert w.client.get(url).json()["counts"]["data_assets"] == 1
    assert w.client.get("/api/tags/9223372036854775800/results").status_code == 404
    assert w.client.get(url, params={"entity_type": "user"}).status_code == 422
    assert w.client.get(url, params={"limit": 101}).status_code == 422


def test_query_count_is_bounded(tags_world: World) -> None:
    # Projections and facets avoid per-result ORM loading across all five target types.
    w = tags_world
    url = assigned(w)
    statements = []

    def observed(connection, cursor, statement, parameters, context, executemany):
        # Only measure this request, leaving fixture setup out of the performance assertion.
        statements.append(statement)

    connection = w.db.connection()
    event.listen(connection, "before_cursor_execute", observed)
    counts = []
    try:
        assert w.client.get(url).status_code == 200
        preview_queries = len(statements)
        for size in (1, 20):
            statements.clear()
            response = w.client.get(
                url, params={"entity_type": "data_product", "limit": size}
            )
            assert response.status_code == 200
            body = response.json()
            assert len(body["results"]) == min(size, body["total"])
            counts.append(len(statements))
    finally:
        event.remove(connection, "before_cursor_execute", observed)
    # All-family previews include six taggable families; paging within one family must not add per-row queries.
    assert preview_queries <= 12
    assert counts[1] <= counts[0] <= preview_queries


@pytest.mark.parametrize("role", ["reader", "owner", "lead", "steward", "custodian"])
def test_governance_roles_do_not_imply_cross_domain_private_reads(
    tags_world: World, role: str
) -> None:
    # Tag discovery cannot turn a governance responsibility into platform-wide catalogue visibility.
    w = tags_world
    url = assigned(w)
    w.actor = w.users[role]
    data = w.client.get(url).json()
    assert data["total"] == 12
    assert data["counts"]["glossaries"] == 2


def test_exact_domain_private_reads_and_updated_order(tags_world: World) -> None:
    # Existing exact-domain stewardship grants private reads; newest timestamps outrank numeric identities.
    from datetime import datetime

    from app.glossaries.model import Glossary

    w = tags_world
    url = assigned(w)
    glossary = w.db.get(Glossary, w.targets[0]["glossary"])
    assert glossary is not None
    glossary.status = "private"
    w.assets["Payments"].updated_at = datetime(2030, 1, 1)
    w.assets["Other"].updated_at = datetime(2029, 1, 1)
    w.db.commit()
    w.actor = w.users["reader"]
    assert w.client.get(url).json()["total"] == 10
    w.actor = w.users["steward"]
    data = w.client.get(url, params={"entity_type": "data_asset", "limit": 1}).json()
    assert data["results"][0]["id"] == w.assets["Payments"].id
    assert data["counts"]["glossaries"] == 2


def test_disabled_service_actor_is_denied(tags_world: World) -> None:
    # The reusable search entry point enforces enabled human access outside HTTP dependencies as well.
    from fastapi import HTTPException

    from app.search.service import search_marketplace

    w = tags_world
    w.users["reader"].is_disabled = True
    with pytest.raises(HTTPException) as error:
        search_marketplace(w.db, w.users["reader"], "", tag_id=w.tags[0].id)
    assert error.value.status_code == 403


def test_reverse_assignments_and_search_share_archived_visibility(
    tags_world: World,
) -> None:
    # Neither reverse route may advertise archived records or count them before pagination.
    w = tags_world
    assigned(w)
    term = w.db.get(BusinessTerm, w.targets[0]["business_term"])
    assert term is not None
    term.archived = True
    w.assets["Payments"].status = "archived"
    w.db.commit()
    w.actor = w.users["reader"]
    search = w.client.get(f"/api/tags/{w.tags[0].id}/results").json()
    reverse = w.client.get(f"/api/tags/{w.tags[0].id}/assignments").json()
    assert reverse["total"] == search["total"] == 10
    assert not any(
        item["entity_type"] == "business_term" and item["entity_id"] == term.id
        for item in reverse["items"]
    )
    assert not any(
        item["entity_type"] == "data_asset"
        and item["entity_id"] == w.assets["Payments"].id
        for item in reverse["items"]
    )
    page = w.client.get(
        f"/api/tags/{w.tags[0].id}/assignments", params={"limit": 1, "offset": 9}
    ).json()
    assert page["total"] == 10 and len(page["items"]) == 1
