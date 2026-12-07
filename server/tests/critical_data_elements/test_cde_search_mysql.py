"""CDE discovery uses canonical Terms and privacy-aware SQL before every count."""

import pytest

from app.business_terms.models.term import BusinessTerm
from app.core.database.session import engine
from app.critical_data_elements.model import CriticalDataElement
from tests.critical_data_elements.test_critical_data_elements_mysql import saved
from tests.tags.test_tags_api_mysql import World
from tests.tags.test_tags_api_mysql import world as tags_world

world = tags_world
pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires migrated isolated PostgreSQL ending in _test; run sequentially",
)


def test_cdes_are_grouped_paginated_and_filterable_without_losing_enterprise(
    world: World,
):
    # Enterprise and domain designations share the Term but remain distinct catalogue results.
    rows = [
        saved(
            world,
            scope,
            justification="CDE discovery marker",
            business_impact="Unique impact phrase",
            owner_id=world.users["owner"].id if scope == 0 else None,
        )
        for scope in (None, 0, 2)
    ]
    root = world.client.get("/api/search", params={"q": "CDE discovery marker"}).json()
    assert root["counts"]["critical_data_elements"] == 3
    assert {
        item["id"]
        for item in root["results"]
        if item["entity_type"] == "critical_data_element"
    } == {row["id"] for row in rows}
    params = {
        "q": "CDE discovery marker",
        "entity_type": "critical_data_element",
        "limit": 1,
    }
    first = world.client.get("/api/search", params=params).json()
    second = world.client.get("/api/search", params={**params, "offset": 1}).json()
    assert first["total"] == second["total"] == 3
    assert first["results"][0]["id"] != second["results"][0]["id"]
    all_rows = world.client.get("/api/search", params={**params, "limit": 20}).json()[
        "results"
    ]
    assert all_rows[0]["subtitle"] == "Enterprise CDE"
    assert (
        all_rows[0]["domain_id"] is None and all_rows[0]["domain_name"] == "All domains"
    )
    filtered = world.client.get(
        "/api/search",
        params={
            **params,
            "domain_ids": world.domains[0].id,
            "owner_ids": world.users["owner"].id,
        },
    ).json()
    assert filtered["total"] == 1 and filtered["results"][0]["id"] == rows[1]["id"]
    assert {item["id"] for item in root["facets"]["owners"]} == {
        world.users["owner"].id
    }
    assert (
        world.client.get(
            "/api/search", params={**params, "statuses": "PROPOSED"}
        ).json()["total"]
        == 3
    )
    assert (
        world.client.get(
            "/api/search", params={**params, "statuses": "APPROVED"}
        ).json()["total"]
        == 0
    )
    assert (
        world.client.get(
            "/api/search", params={**params, "statuses": "published"}
        ).status_code
        == 422
    )
    assert (
        world.client.get(
            "/api/search", params={**params, "q": "Unique impact phrase"}
        ).json()["total"]
        == 3
    )
    assert (
        world.client.get(
            "/api/search", params={**params, "q": rows[0]["business_term"]["name"]}
        ).json()["total"]
        == 3
    )


def test_private_and_archived_terms_do_not_leak_cdes_into_facets_or_counts(
    world: World,
):
    # Names, counts and owner/domain facets must all apply the identical Term read restriction.
    visible = saved(
        world, 0, justification="Visibility marker", owner_id=world.users["owner"].id
    )
    hidden = saved(
        world, 1, 1, justification="Visibility marker", owner_id=world.users["admin"].id
    )
    archived = saved(world, 2, 2, justification="Visibility marker")
    term = world.db.get(BusinessTerm, archived["business_term_id"])
    assert term is not None
    term.archived = True
    world.db.commit()
    world.actor = world.users["reader"]
    result = world.client.get(
        "/api/search",
        params={"q": "Visibility marker", "entity_type": "critical_data_element"},
    ).json()
    assert result["total"] == result["counts"]["critical_data_elements"] == 1
    assert [row["id"] for row in result["results"]] == [visible["id"]]
    assert {row["id"] for row in result["facets"]["domains"]} == {world.domains[0].id}
    assert {row["id"] for row in result["facets"]["owners"]} == {
        world.users["owner"].id
    }
    assert hidden["id"] not in {row["id"] for row in result["results"]}
    # A nullable accountable owner never removes an otherwise readable designation.
    row = world.db.get(CriticalDataElement, visible["id"])
    assert row is not None
    row.owner_id = None
    world.db.commit()
    assert (
        world.client.get(
            "/api/search",
            params={"q": "Visibility marker", "content_types": "critical_data_element"},
        ).json()["total"]
        == 1
    )


def test_mcp_cde_search_reuses_scoped_counts_without_enterprise_or_private_leakage(
    world: World,
):
    # External readers may discover only their assigned designation domain, independently of the Term's domain.
    from app.authorization.agent_scope import scoped_agent_session
    from app.authorization.principal import AgentPrincipal
    from app.mcp.schemas import SearchCriticalDataElementsInput
    from app.mcp.service import search_critical_data_elements

    rows = [
        saved(world, scope, justification="MCP CDE marker") for scope in (None, 0, 2)
    ]
    saved(world, 0, 1, justification="MCP CDE marker")
    data = SearchCriticalDataElementsInput(query="MCP CDE marker", limit=1)
    agent = AgentPrincipal(
        1,
        2,
        "Scoped CDE reader",
        world.domains[0].id,
        "reader",
        frozenset({"cde_search"}),
    )
    with scoped_agent_session(world.db, agent):
        response = search_critical_data_elements(data, world.db, agent)
        assert response.pagination.total == 1 and not response.pagination.has_more
        assert [item.id for item in response.items] == [rows[1]["id"]]
        assert (
            response.items[0].scope == "DOMAIN"
            and response.items[0].criticality.value == "HIGH"
        )
        assert response.items[0].url.endswith(
            f"#critical-data-elements/{rows[1]['id']}"
        )
        assert (
            search_critical_data_elements(
                SearchCriticalDataElementsInput(
                    query=data.query, domain_ids=[world.domains[2].id]
                ),
                world.db,
                agent,
            ).pagination.total
            == 0
        )
    human = search_critical_data_elements(
        SearchCriticalDataElementsInput(query=data.query),
        world.db,
        world.users["reader"],
    )
    assert human.pagination.total == 3
    assert any(item.scope == "ENTERPRISE" for item in human.items)
    assert (
        search_critical_data_elements(
            SearchCriticalDataElementsInput(query=data.query, offset=3),
            world.db,
            world.users["reader"],
        ).items
        == []
    )


def test_general_mcp_discovery_preserves_cde_scope_and_links(world: World, monkeypatch):
    # General discovery must turn authorized CDE projections into navigable results without widening their scope.
    from contextlib import nullcontext

    from app.authorization.principal import AgentPrincipal
    from app.mcp import marketplace_search

    saved(world, None, justification="CDE fusion marker")
    visible = saved(world, 0, justification="CDE fusion marker")
    saved(world, 2, justification="CDE fusion marker")
    saved(world, 0, 1, justification="CDE fusion marker")
    actor = AgentPrincipal(
        1,
        2,
        "Discovery reader",
        world.domains[0].id,
        "reader",
        frozenset({"data_management_search"}),
    )
    monkeypatch.setattr(
        marketplace_search, "SessionLocal", lambda: nullcontext(world.db)
    )
    data = marketplace_search.SearchMarketplaceInput(
        query="CDE fusion marker",
        entity_types=["critical_data_element"],
    )
    keywords, truncated = marketplace_search.keyword_candidates(
        data, actor, ["critical_data_element"]
    )
    result = marketplace_search.combine(
        data, keywords, [], ["critical_data_element"], truncated, []
    )
    assert [item.id for item in result.results] == [visible["id"]]
    assert result.results[0].url.endswith(f"#critical-data-elements/{visible['id']}")
