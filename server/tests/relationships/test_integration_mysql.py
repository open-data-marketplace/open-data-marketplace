"""Integrated validation of glossary, revisions, relationships and the graph read model.

Runs the development seeder (scripts/dev_fixtures.py) against an isolated PostgreSQL 8 database
and checks the cross-feature guarantees. Skipped unless DB_NAME ends with "_test".
"""
# ruff: noqa: F811

from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select

from app.business_terms.models.revision import BusinessTermRevision
from app.core.dependencies import get_current_user
from app.main import app
from app.relationships.models.relationship import BusinessTermRelationship
from scripts.dev_fixtures import HIGH_DEGREE_SPOKES, Fixtures, seed
from tests.relationships.test_relationships_mysql import (  # noqa: F401
    client,
    db,
    pytestmark,
    world,
)


class Env:
    def __init__(self, fx: Fixtures) -> None:
        self.fx = fx
        self.acting = [fx.users["steward"]]
        app.dependency_overrides[get_current_user] = lambda: self.acting[0]

    def act_as(self, name: str) -> None:
        self.acting[0] = self.fx.users[name]

    def term(self, key: str) -> int:
        return self.fx.terms[key]


@pytest.fixture
def env(world, db) -> Env:
    return Env(seed(db))


def graph(term_id: int, expect: int = 200, **params):
    response = client.get(f"/business-terms/{term_id}/graph", params=params)
    assert response.status_code == expect, response.text
    return response.json()


def related(term_id: int, **params) -> list[dict]:
    response = client.get(f"/business-terms/{term_id}/relationships", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def edge_ids(body) -> set[int]:
    return {e["id"] for e in body["edges"]}


def save_working(term_id: int, **changes):
    current = client.get(f"/business-terms/{term_id}")
    body = {
        "name": current.json()["name"],
        "definition": "x",
        "properties": [],
        **changes,
    }
    return client.put(
        f"/business-terms/{term_id}/working",
        json=body,
        headers={"If-Match": current.headers["ETag"]},
    )


def publish(term_id: int) -> None:
    term = client.get(f"/business-terms/{term_id}")
    response = client.post(
        f"/business-terms/{term_id}/working/publish",
        json={"revision_id": term.json()["working_revision_id"]},
        headers={"If-Match": term.headers["ETag"]},
    )
    assert response.status_code == 200, response.text


def test_fixture_shape(env) -> None:
    fx = env.fx
    assert fx.cycle_rejection_status in (409, 422)
    assert len([k for k in fx.terms if k.startswith("spoke_")]) == HIGH_DEGREE_SPOKES
    # Ordinary cycle is stored in both directions; the hierarchy cycle is not.
    assert "customer>customer:related_to>account" in fx.relationships
    assert "account>customer:related_to>customer" in fx.relationships
    assert "party>customer:is_a>customer" not in fx.relationships
    assert graph(env.term("orphan"))["edges"] == []


def test_editing_and_renaming_keep_relationship_identity(env) -> None:
    customer = env.term("customer")
    before = {
        r["id"]: r["object_term_id"] for r in related(customer, direction="outgoing")
    }
    assert before

    saved = save_working(customer, name="Client", definition="Reworded meaning")
    assert saved.status_code == 200, saved.text
    publish(customer)

    after = {
        r["id"]: r["object_term_id"] for r in related(customer, direction="outgoing")
    }
    assert after == before
    body = graph(customer, direction="outgoing", depth=1)
    assert edge_ids(body) == set(before)
    assert body["nodes"][0]["name"] == "Client"
    # Revision history survives the rename and keeps the old name.
    names = [
        r["name"] for r in client.get(f"/business-terms/{customer}/revisions").json()
    ]
    assert "Customer" in names and "Client" in names


def test_published_stays_visible_while_working_draft_exists(env) -> None:
    account = env.term("account")
    term = client.get(f"/business-terms/{account}").json()
    assert term["working_revision_id"] and term["published_revision_id"]
    assert not term["definition"].startswith("DRAFT")
    assert client.get(f"/business-terms/{account}/published").json()["properties"] == []

    env.act_as("reader")
    assert client.get(f"/business-terms/{account}/working").status_code == 403
    body = graph(account)
    node = next(n for n in body["nodes"] if n["id"] == account)
    assert "DRAFT" not in node["definition_preview"]
    # The unpublished Account -> Party assertion is invisible to readers and in the graph.
    party = env.term("party")
    assert party not in {
        r["object_term_id"] for r in related(account, direction="outgoing")
    }
    env.act_as("steward")
    draft_targets = {
        r["object_term_id"]: r["state"] for r in related(account, direction="outgoing")
    }
    assert draft_targets[party] == "draft"
    assert all(
        e["target_term_id"] != party
        for e in graph(account)["edges"]
        if e["source_term_id"] == account
    )


def test_same_name_terms_never_merge(env) -> None:
    a, b = env.term("customer"), env.term("finance_customer")
    assert a != b
    found = client.get("/business-terms", params={"q": "Customer"}).json()
    by_id = {t["id"]: t["glossary_id"] for t in found}
    assert by_id[a] != by_id[b]
    body = graph(a, depth=1)
    assert b not in {n["id"] for n in body["nodes"]}
    assert a not in {n["id"] for n in graph(b, depth=1)["nodes"]}
    # Renaming one never touches the other.
    assert save_working(a, name="Customer", definition="changed").status_code == 200
    assert (
        client.get(f"/business-terms/{b}").json()["definition"]
        == "The finance view of a payer."
    )


def test_table_and_graph_expose_the_same_published_assertions(env) -> None:
    env.act_as("reader")
    for key in ("customer", "account", "product", "party", "hub"):
        term_id = env.term(key)
        table = {
            r["id"] for r in related(term_id, limit=200) if r["state"] == "published"
        }
        body = graph(term_id, edge_limit=1000, node_limit=500)
        incident = {
            e["id"]
            for e in body["edges"]
            if term_id in (e["source_term_id"], e["target_term_id"])
        }
        # Human table and graph reads include published assertions across every glossary label.
        assert incident == table, key
        nodes = {n["id"] for n in body["nodes"]}
        assert all(
            e["source_term_id"] in nodes and e["target_term_id"] in nodes
            for e in body["edges"]
        )


def test_authoring_follows_publication_policy(env) -> None:
    party, product = env.term("party"), env.term("product")
    kind = env.fx.types["customer:related_to"]
    env.act_as("reader")
    denied = client.post(
        f"/business-terms/{party}/relationships",
        json={"relationship_type_id": kind, "object_term_id": product},
    )
    assert denied.status_code == 403

    env.act_as("steward")
    created = client.post(
        f"/business-terms/{party}/relationships",
        json={"relationship_type_id": kind, "object_term_id": product},
    )
    assert created.status_code == 201 and created.json()["state"] == "draft"
    assert created.json()["id"] not in edge_ids(graph(party))
    publish(party)
    assert created.json()["id"] in edge_ids(graph(party))

    # A published assertion cannot be edited in place; retiring is staged until publish.
    path = f"/business-terms/{party}/relationships/{created.json()['id']}"
    etag = client.get(path).headers["ETag"]
    assert client.delete(path, headers={"If-Match": etag}).status_code == 409
    assert client.post(f"{path}/retire", headers={"If-Match": etag}).status_code == 200
    assert created.json()["id"] in edge_ids(graph(party))
    publish(party)
    assert created.json()["id"] not in edge_ids(graph(party))


def test_private_glossary_names_and_graph_paths_are_hidden(env) -> None:
    secret = env.term("secret")
    customer = env.term("customer")
    restricted = env.fx.glossaries["restricted"]
    env.act_as("admin")
    admin_view = graph(customer)
    assert secret in {n["id"] for n in admin_view["nodes"]}
    admin_edges = len(admin_view["edges"])

    for name in ("reader",):
        env.act_as(name)
        body = graph(customer)
        assert "Secret" not in str(body) and "Restricted" not in str(body)
        assert secret not in {n["id"] for n in body["nodes"]}
        assert len(body["edges"]) < admin_edges
        root = next(n for n in body["nodes"] if n["id"] == customer)
        assert root["more_neighbors"] == 0
        graph(secret, expect=404)
        assert client.get(f"/business-terms/{secret}").status_code == 404
        assert not client.get("/business-terms", params={"q": "Secret"}).json()
        assert client.get(f"/glossaries/{restricted}").status_code == 404
        assert client.get(f"/glossaries/{restricted}/relationships").status_code == 404
        assert "Secret" not in str(related(customer))
        overview = client.get(
            f"/glossaries/{env.fx.glossaries['customer']}/relationships",
            params={"limit": 100},
        )
        assert "Secret" not in overview.text
        probe = client.post(
            f"/business-terms/{customer}/relationships",
            json={
                "relationship_type_id": env.fx.types["customer:related_to"],
                "object_term_id": secret,
            },
        )
        assert probe.status_code == 403
    # Owners and the exact-domain governance team retain the complete graph.
    for name in ("steward", "private_owner"):
        env.act_as(name)
        assert client.get(f"/glossaries/{restricted}").status_code == 200
        assert client.get(f"/business-terms/{secret}").status_code == 200
        assert secret in {node["id"] for node in graph(customer)["nodes"]}


def test_duplicate_relationships_cannot_arise_concurrently(env, db) -> None:
    party, product = env.term("party"), env.term("product")
    kind = env.fx.types["customer:related_to"]

    def attempt(_: int) -> int:
        return client.post(
            f"/business-terms/{party}/relationships",
            json={"relationship_type_id": kind, "object_term_id": product},
        ).status_code

    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(attempt, range(8)))
    assert statuses.count(201) == 1
    assert set(statuses) <= {201, 409}
    count = db.scalar(
        select(func.count())
        .select_from(BusinessTermRelationship)
        .where(
            BusinessTermRelationship.subject_term_id == party,
            BusinessTermRelationship.object_term_id == product,
            BusinessTermRelationship.relationship_type_id == kind,
        )
    )
    assert count == 1


def test_archival_keeps_history_and_removes_published_availability(env, db) -> None:
    product, account = env.term("product"), env.term("account")
    assert product in {n["id"] for n in graph(account)["nodes"]}
    etag = client.get(f"/business-terms/{product}").headers["ETag"]
    archived = client.post(
        f"/business-terms/{product}/archive", headers={"If-Match": etag}
    )
    assert archived.status_code == 200
    graph(product, expect=404)
    body = graph(account)
    assert product not in {n["id"] for n in body["nodes"]}
    assert all(
        product not in (e["source_term_id"], e["target_term_id"]) for e in body["edges"]
    )
    # Nothing was deleted: revisions remain and the assertion rows are intact.
    assert db.scalar(
        select(func.count())
        .select_from(BusinessTermRevision)
        .where(BusinessTermRevision.business_term_id == product)
    )
    assert len(client.get(f"/business-terms/{product}/revisions").json()) >= 1
    new_link = client.post(
        f"/business-terms/{account}/relationships",
        json={
            "relationship_type_id": env.fx.types["customer:related_to"],
            "object_term_id": product,
        },
    )
    assert new_link.status_code in (409, 422)

    restored = client.post(
        f"/business-terms/{product}/restore",
        headers={"If-Match": archived.headers["ETag"]},
    )
    assert restored.status_code == 200
    assert product in {n["id"] for n in graph(account)["nodes"]}


def test_graph_limits_and_expansion_are_deterministic(env) -> None:
    hub = env.term("hub")
    first = graph(hub, node_limit=6, edge_limit=200)
    assert first["truncation"]["truncated"] is True
    assert first["truncation"]["reasons"] == ["node_limit"]
    assert len(first["nodes"]) <= 6 and first["truncation"]["next_cursor"]
    assert first["nodes"][0]["more_neighbors"] > 0

    seen_edges = edge_ids(first)
    cursor = first["truncation"]["next_cursor"]
    while cursor:
        page = graph(hub, node_limit=6, edge_limit=200, cursor=cursor)
        assert not (edge_ids(page) & seen_edges)
        seen_edges |= edge_ids(page)
        cursor = page["truncation"]["next_cursor"]
    assert len(seen_edges) == HIGH_DEGREE_SPOKES

    again = graph(hub, node_limit=6, edge_limit=200)
    assert [n["id"] for n in again["nodes"]] == [n["id"] for n in first["nodes"]]
    # Budgets are validated rather than silently clamped.
    graph(hub, expect=422, depth=4)
    graph(hub, expect=422, node_limit=501)
    graph(hub, expect=422, edge_limit=1001)


def test_existing_marketplace_endpoints_stay_compatible(env) -> None:
    env.act_as("admin")
    for path in (
        "/domains",
        "/data-products",
        "/use-cases",
        "/glossaries",
        "/business-terms",
    ):
        response = client.get(path)
        assert response.status_code == 200, path
    glossaries = client.get("/glossaries").json()
    assert {g["name"] for g in glossaries} >= {"Customer Master", "Restricted"}
