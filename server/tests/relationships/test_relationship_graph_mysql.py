"""Term-centered relationship graph API against an isolated PostgreSQL 8 database."""
# ruff: noqa: F811

import pytest
from sqlalchemy import event, update

from app.business_terms.models.term import BusinessTerm
from app.glossaries.model import Glossary
from app.relationships.graph import repository as graph_repository
from tests.relationships.test_relationships_mysql import (  # noqa: F401
    client,
    create_term,
    db,
    link,
    make_type,
    publish,
    pytestmark,
    world,
)


@pytest.fixture(autouse=True)
def enable_graph_fixture_links(world, db):
    # Graph visibility scenarios explicitly allow links; private glossary access still applies.
    for identity in (world.glossary_a, world.glossary_b, world.glossary_private):
        glossary = db.get_one(Glossary, identity)
        glossary.allow_incoming_cross_glossary_relationships = True
        glossary.allow_outgoing_cross_glossary_relationships = True
    db.commit()


def pub_term(world, glossary_id: int, name: str, **extra) -> int:
    return create_term(world, glossary_id, name, **extra)


def edge(world, subject: int, kind: int, obj: int) -> int:
    """Create a published assertion; the subject is republished to publish it."""
    created = link(subject, kind, obj)
    assert created.status_code == 201, created.text
    publish(subject)
    return created.json()["id"]


def graph(term_id: int, expect: int = 200, **params):
    response = client.get(f"/business-terms/{term_id}/graph", params=params)
    assert response.status_code == expect, response.text
    return response.json()


def ids(body, key: str) -> list[int]:
    return [item["id"] for item in body[key]]


def assert_valid(body) -> None:
    nodes = set(ids(body, "nodes"))
    assert body["root_id"] in nodes
    for e in body["edges"]:
        assert e["source_term_id"] in nodes and e["target_term_id"] in nodes


def test_isolated_root_is_always_returned(world) -> None:
    a = pub_term(world, world.glossary_a, "Lonely")
    body = graph(a)
    assert body["root_id"] == a
    assert "root_term_id" not in body
    assert all("depth" not in node for node in body["nodes"])
    assert ids(body, "nodes") == [a] and body["edges"] == []
    assert body["nodes"][0]["is_root"] and body["nodes"][0]["more_neighbors"] == 0
    assert body["truncation"] == {
        "truncated": False,
        "reasons": [],
        "next_cursor": None,
    }
    assert body["limits"] == {
        "depth": 3,
        "node_limit": 100,
        "edge_limit": 200,
        "direction": "both",
        "relationship_type_ids": [],
    }
    assert_valid(body)


@pytest.mark.parametrize(
    "kind", ["business_term", "business_object", "business_attribute"]
)
def test_graphs_expose_the_published_concept_kind(world, kind: str) -> None:
    # Each graph mode needs the published kind to render the same concept identity.
    concept = pub_term(world, world.glossary_a, "Typed concept", kind=kind)

    assert graph(concept)["nodes"][0]["kind"] == kind
    nodes, _ = complete_glossary_graph(world.glossary_a)
    assert nodes[concept]["kind"] == kind


def test_graphs_expose_published_criticality_per_relationship(world) -> None:
    # The draft does not enter the graph until the source term is published.
    customer, company, address = (
        pub_term(world, world.glossary_a, name)
        for name in ("Customer", "Company", "Address")
    )
    has = make_type(world.glossary_a, "has")
    ordinary = edge(world, company, has["id"], address)
    draft = client.post(
        f"/business-terms/{customer}/relationships",
        json={
            "relationship_type_id": has["id"],
            "object_term_id": address,
            "is_critical": True,
        },
    )
    assert draft.status_code == 201, draft.text
    assert ids(graph(address), "edges") == [ordinary]

    publish(customer)
    expected = {ordinary: False, draft.json()["id"]: True}
    _, glossary_edges = complete_glossary_graph(world.glossary_a)
    for edges in (graph(address)["edges"], glossary_edges.values()):
        assert {row["id"]: row["is_critical"] for row in edges} == expected


def test_filters_that_remove_every_edge_keep_the_root(world) -> None:
    a, b = (pub_term(world, world.glossary_a, n) for n in ("Filtered", "Other"))
    owns = make_type(world.glossary_a, "owns")
    uses = make_type(world.glossary_a, "uses")
    edge(world, a, owns["id"], b)

    for params in (
        {"relationship_type_ids": [uses["id"]]},
        {"direction": "incoming"},
        {"relationship_type_ids": [uses["id"]], "direction": "both", "depth": 3},
    ):
        body = graph(a, expect=200, **params)
        assert body["root_id"] == a
        assert ids(body, "nodes") == [a] and body["edges"] == []
        assert body["nodes"][0]["is_root"]
        assert body["truncation"]["truncated"] is False
        assert body["limits"]["direction"] == params.get("direction", "both")


def test_root_must_be_readable_published_and_active(world, db) -> None:
    draft = create_term(world, world.glossary_a, "Draft only", status="draft")
    graph(draft, expect=404)
    graph(999999, expect=404)
    archived = pub_term(world, world.glossary_a, "Gone")
    db.execute(
        update(BusinessTerm).where(BusinessTerm.id == archived).values(archived=True)
    )
    db.commit()
    graph(archived, expect=404)

    world.act_as(world.admin)
    private = pub_term(world, world.glossary_private, "Secret")
    world.act_as(world.owner)
    graph(private, expect=404)


def test_traversal_directions_depth_and_type_filter(world) -> None:
    a, b, c, d = (pub_term(world, world.glossary_a, n) for n in "ABCD")
    owns = make_type(world.glossary_a, "owns")
    uses = make_type(world.glossary_a, "uses")
    ab = edge(world, a, owns["id"], b)
    bc = edge(world, b, owns["id"], c)
    da = edge(world, d, uses["id"], a)

    one = graph(b, depth=1)
    assert sorted(ids(one, "edges")) == [ab, bc]
    assert {e["id"]: e["direction"] for e in one["edges"]} == {
        ab: "incoming",
        bc: "outgoing",
    }
    assert_valid(one)

    out = graph(a, direction="outgoing", depth=3)
    assert ids(out, "edges") == [ab, bc]
    assert {n["id"]: n["distance_from_root"] for n in out["nodes"]} == {
        a: 0,
        b: 1,
        c: 2,
    }
    assert out["edges"][1]["direction"] == "indirect"
    assert_valid(out)

    shallow = graph(a, direction="outgoing", depth=1)
    assert ids(shallow, "edges") == [ab]
    node_b = next(n for n in shallow["nodes"] if n["id"] == b)
    assert node_b["more_neighbors"] == 1  # b -> c lies outside the page

    incoming = graph(a, direction="incoming")
    assert ids(incoming, "edges") == [da]

    only_uses = graph(a, relationship_type_ids=[uses["id"]])
    assert ids(only_uses, "edges") == [da]
    assert only_uses["limits"]["relationship_type_ids"] == [uses["id"]]


def test_more_neighbors_counts_authorized_edges_outside_page(world) -> None:
    a, b, c = (pub_term(world, world.glossary_a, n) for n in "ABC")
    kind = make_type(world.glossary_a)
    edge(world, a, kind["id"], b)
    edge(world, b, kind["id"], c)
    body = graph(a, direction="outgoing", depth=1)
    node_b = next(n for n in body["nodes"] if n["id"] == b)
    assert node_b["more_neighbors"] == 1
    assert next(n for n in body["nodes"] if n["id"] == a)["more_neighbors"] == 0


def test_cycles_and_self_links_terminate(world) -> None:
    a, b, c = (pub_term(world, world.glossary_a, n) for n in "ABC")
    kind = make_type(world.glossary_a)
    edge(world, a, kind["id"], b)
    edge(world, b, kind["id"], c)
    edge(world, c, kind["id"], a)
    body = graph(a, depth=3)
    assert len(body["edges"]) == 3 and len(body["nodes"]) == 3
    assert len(set(ids(body, "edges"))) == 3
    assert_valid(body)

    loop_kind = make_type(world.glossary_a, "loops", allow_self=True)
    s = pub_term(world, world.glossary_a, "Selfish")
    loop = edge(world, s, loop_kind["id"], s)
    body = graph(s)
    assert ids(body, "edges") == [loop]
    assert body["edges"][0]["direction"] == "outgoing"
    assert body["nodes"][0]["more_neighbors"] == 0


def test_high_degree_node_paginates_deterministically(world) -> None:
    hub = pub_term(world, world.glossary_a, "Hub")
    kind = make_type(world.glossary_a)
    expected = [
        edge(world, hub, kind["id"], pub_term(world, world.glossary_a, f"T{i}"))
        for i in range(7)
    ]
    first = graph(hub, edge_limit=3)
    assert ids(first, "edges") == expected[:3]
    assert first["truncation"]["truncated"]
    assert first["truncation"]["reasons"] == ["edge_limit"]
    assert next(n for n in first["nodes"] if n["is_root"])["more_neighbors"] == 4
    assert_valid(first)

    collected = list(ids(first, "edges"))
    cursor = first["truncation"]["next_cursor"]
    pages = 1
    while cursor:
        page = graph(hub, edge_limit=3, cursor=cursor)
        assert_valid(page)
        collected += ids(page, "edges")
        cursor = page["truncation"]["next_cursor"]
        pages += 1
    assert collected == expected and pages == 3
    assert graph(hub, edge_limit=3) == first  # repeatable


def test_node_limit_truncates_and_still_progresses(world) -> None:
    hub = pub_term(world, world.glossary_a, "Hub")
    kind = make_type(world.glossary_a)
    expected = [
        edge(world, hub, kind["id"], pub_term(world, world.glossary_a, f"T{i}"))
        for i in range(4)
    ]
    page = graph(hub, node_limit=3)
    assert len(page["nodes"]) <= 3 and ids(page, "edges") == expected[:2]
    assert page["truncation"]["reasons"] == ["node_limit"]
    collected = ids(page, "edges")
    cursor = page["truncation"]["next_cursor"]
    while cursor:
        page = graph(hub, node_limit=3, cursor=cursor)
        assert len(page["nodes"]) <= 3
        assert_valid(page)
        collected += ids(page, "edges")
        cursor = page["truncation"]["next_cursor"]
    assert collected == expected


def test_private_glossaries_block_unauthorized_traversal(world) -> None:
    world.act_as(world.admin)
    a = pub_term(world, world.glossary_a, "A")
    secret = pub_term(world, world.glossary_private, "Secret")
    beyond = pub_term(world, world.glossary_a, "Beyond")
    kind = make_type(world.glossary_a)
    private_kind = make_type(world.glossary_private, "p")
    to_secret = edge(world, a, kind["id"], secret)
    edge(world, secret, private_kind["id"], beyond)

    admin_view = graph(a, depth=3)
    assert secret in ids(admin_view, "nodes") and beyond in ids(admin_view, "nodes")
    assert_valid(admin_view)

    world.act_as(world.owner)
    visible = graph(a, depth=3)
    # A hidden intermediary cannot reveal either its own name or onward neighbours.
    assert set(ids(visible, "nodes")) == {a}
    assert to_secret not in ids(visible, "edges")
    assert_valid(visible)

    world.act_as(world.other)
    assert secret in ids(graph(a), "nodes")
    # The private glossary owner may traverse the complete readable graph.
    assert beyond in ids(graph(a, depth=3), "nodes")


def test_drafts_retired_and_unpublished_terms_are_excluded(world) -> None:
    a = pub_term(world, world.glossary_a, "A")
    b = pub_term(world, world.glossary_a, "B")
    unpublished = create_term(world, world.glossary_a, "NotYet", status="draft")
    kind = make_type(world.glossary_a)
    published = edge(world, a, kind["id"], b)

    # A draft assertion and a draft-only target never show up in the graph.
    created = link(a, kind["id"], unpublished)
    assert created.status_code in (201, 409, 422)
    body = graph(a)
    assert ids(body, "edges") == [published]
    assert unpublished not in ids(body, "nodes")


def test_published_content_wins_over_working_draft(world) -> None:
    a = pub_term(world, world.glossary_a, "Customer")
    term = client.get(f"/business-terms/{a}")
    started = client.put(
        f"/business-terms/{a}/working",
        json={"name": "Client (draft)", "definition": "draft text"},
        headers={"If-Match": term.headers["ETag"]},
    )
    if started.status_code == 200:
        node = graph(a)["nodes"][0]
        assert node["name"] == "Customer"
        assert "draft" not in node["definition_preview"]
    assert graph(a)["nodes"][0]["glossary_name"] == "A"


def test_same_name_terms_in_different_glossaries_stay_separate(world) -> None:
    a1 = pub_term(world, world.glossary_a, "Account")
    a2 = pub_term(world, world.glossary_b, "Account")
    kind = make_type(world.glossary_a)
    edge(world, a1, kind["id"], a2)
    body = graph(a1)
    names = {n["id"]: (n["name"], n["glossary_id"]) for n in body["nodes"]}
    assert names == {
        a1: ("Account", world.glossary_a),
        a2: ("Account", world.glossary_b),
    }
    assert body["edges"][0]["owning_glossary_id"] == world.glossary_a


def test_validation_of_budgets_and_cursor(world) -> None:
    a = pub_term(world, world.glossary_a, "A")
    for params in (
        {"depth": 0},
        {"depth": 4},
        {"node_limit": 2},
        {"node_limit": 501},
        {"edge_limit": 0},
        {"edge_limit": 1001},
        {"direction": "sideways"},
        {"cursor": "garbage"},
    ):
        graph(a, expect=422, **params)
    kind = make_type(world.glossary_a)
    for i in range(3):
        edge(world, a, kind["id"], pub_term(world, world.glossary_a, f"T{i}"))
    cursor = graph(a, edge_limit=1)["truncation"]["next_cursor"]
    graph(a, expect=422, edge_limit=1, cursor=cursor, direction="outgoing")
    graph(a, expect=422, edge_limit=1, cursor=cursor, depth=2)


def test_graph_is_read_only(world) -> None:
    a = pub_term(world, world.glossary_a, "A")
    response = client.post(f"/business-terms/{a}/graph", json={})
    assert response.status_code == 405
    assert pytest is not None


def glossary_graph(glossary_id: int, **params):
    response = client.get(f"/glossaries/{glossary_id}/graph", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def complete_glossary_graph(glossary_id: int, page_size: int = 1):
    nodes, edges = {}, {}
    cursor = None
    seen = set()
    while True:
        body = glossary_graph(
            glossary_id, page_size=page_size, **({"cursor": cursor} if cursor else {})
        )
        assert body["mode"] == "glossary_model" and body["root_id"] is None
        assert all(
            not node["is_root"] and node["distance_from_root"] is None
            for node in body["nodes"]
        )
        page_ids = set(ids(body, "nodes"))
        assert all(
            e["source_term_id"] in page_ids and e["target_term_id"] in page_ids
            for e in body["edges"]
        )
        nodes.update({node["id"]: node for node in body["nodes"]})
        edges.update({item["id"]: item for item in body["edges"]})
        cursor = body["truncation"]["next_cursor"]
        if not cursor:
            assert not body["truncation"]["truncated"]
            assert (
                len(nodes) == body["total_nodes"] and len(edges) == body["total_edges"]
            )
            return nodes, edges
        assert cursor not in seen
        seen.add(cursor)


def test_glossary_model_includes_disconnected_groups_isolated_first_and_boundary_only(
    world,
    db,
):
    lonely, a, b, c, d = (
        pub_term(world, world.glossary_a, name)
        for name in ("First isolated", "A", "B", "C", "D")
    )
    external_out, external_in, foreign_other = (
        pub_term(world, world.glossary_b, name)
        for name in ("Outside out", "Outside in", "Unrelated foreign")
    )
    kind = make_type(world.glossary_a)
    foreign_kind = make_type(world.glossary_b)
    expected = {
        edge(world, a, kind["id"], b),
        edge(world, c, kind["id"], d),
        edge(world, b, kind["id"], external_out),
        edge(world, external_in, foreign_kind["id"], c),
    }
    edge(world, external_out, foreign_kind["id"], foreign_other)
    nodes, edges = complete_glossary_graph(world.glossary_a)
    assert set(nodes) == {lonely, a, b, c, d, external_out, external_in}
    assert set(edges) == expected
    for term_id in (lonely, a, b, c, d):
        assert (
            nodes[term_id]["belongs_to_selected_glossary"]
            and not nodes[term_id]["is_external_context"]
        )
    for term_id in (external_in, external_out):
        assert (
            nodes[term_id]["is_external_context"]
            and not nodes[term_id]["belongs_to_selected_glossary"]
        )
    assert complete_glossary_graph(world.glossary_a, page_size=500) == (nodes, edges)

    # Graph totals must include isolated Terms and external context within one database round trip.
    queries: list[None] = []

    def count_read(*_arguments: object) -> None:
        # Repeated count queries would re-evaluate the same visibility rules and can choose inconsistent plans.
        queries.append(None)

    connection = db.connection()
    event.listen(connection, "before_cursor_execute", count_read)
    try:
        assert graph_repository.glossary_counts(db, world.glossary_a, world.owner) == (
            len(nodes),
            len(edges),
        )
    finally:
        event.remove(connection, "before_cursor_execute", count_read)
    assert len(queries) == 1


def test_default_three_hops_shortest_distances_incoming_cycles_and_boundary_edges(
    world,
):
    root, six, nine, eleven, twelve, side = (
        pub_term(world, world.glossary_a, name)
        for name in ("4", "6", "9", "11", "12", "Side")
    )
    kind = make_type(world.glossary_a)
    expected = {
        edge(world, root, kind["id"], six),
        edge(world, nine, kind["id"], six),
        edge(world, nine, kind["id"], eleven),
    }
    outside = edge(world, eleven, kind["id"], twelve)
    expected.add(edge(world, side, kind["id"], nine))
    # Both third-hop nodes already reached: this edge must also be returned.
    expected.add(edge(world, eleven, kind["id"], side))
    expected.add(edge(world, six, kind["id"], root))
    body = graph(root)
    assert body["mode"] == "term_neighborhood" and body["root_id"] == root
    assert {node["id"]: node["distance_from_root"] for node in body["nodes"]} == {
        root: 0,
        six: 1,
        nine: 2,
        eleven: 3,
        side: 3,
    }
    assert set(ids(body, "edges")) == expected
    assert twelve not in ids(body, "nodes") and outside not in ids(body, "edges")
    assert_valid(body)
    # An additional path makes the shortest distance to eleven one hop.
    expected.add(edge(world, root, kind["id"], eleven))
    body = graph(root)
    assert (
        next(node for node in body["nodes"] if node["id"] == eleven)[
            "distance_from_root"
        ]
        == 1
    )
    assert len(ids(body, "edges")) == len(set(ids(body, "edges")))


def test_glossary_model_authorization_lifecycle_and_published_revision(world, db):
    world.act_as(world.admin)
    active = pub_term(world, world.glossary_a, "Published name")
    hidden = pub_term(world, world.glossary_private, "Secret")
    archived = pub_term(world, world.glossary_a, "Archived")
    draft = create_term(world, world.glossary_a, "Draft", status="draft")
    kind = make_type(world.glossary_a)
    edge(world, active, kind["id"], hidden)
    edge(world, active, kind["id"], archived)
    db.execute(
        update(BusinessTerm).where(BusinessTerm.id == archived).values(archived=True)
    )
    db.commit()
    response = client.get(f"/business-terms/{active}")
    saved = client.put(
        f"/business-terms/{active}/working",
        json={"name": "Unpublished rename", "definition": "Draft definition"},
        headers={"If-Match": response.headers["ETag"]},
    )
    assert saved.status_code == 200, saved.text
    world.act_as(world.owner)
    nodes, edges = complete_glossary_graph(world.glossary_a)
    assert set(nodes) == {active} and not edges
    assert nodes[active]["name"] == "Published name"
    assert draft not in nodes and archived not in nodes
    assert client.get(f"/glossaries/{world.glossary_private}/graph").status_code == 404
    assert (
        client.get(
            f"/glossaries/{world.glossary_a}/graph", params={"cursor": "garbage"}
        ).status_code
        == 422
    )
