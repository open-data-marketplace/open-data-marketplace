"""Glossary hierarchy behavior against a real, isolated PostgreSQL 8 database.

Skipped unless DB_NAME ends with "_test" because the fixture empties the tables.
Prepare it with `DB_NAME=<name>_test alembic upgrade head`.
"""

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from threading import Barrier

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.activity.model import MarketplaceActivity
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import SessionLocal, engine
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.glossaries.schemas import GlossaryWrite
from app.glossaries.service import update_glossary
from app.main import app
from app.mcp import service as mcp_service
from app.mcp.governance_gaps import FindGovernanceGapsInput, find_governance_gaps
from app.mcp.marketplace_search import DiscoveryRepository
from app.semantic_index.retrieval.settings import RetrievalSettings
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from tests.mysql_test_data import clear_test_database

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)

client = TestClient(app)


@dataclass
class World:
    admin: User
    owner: User
    other: User
    domain_id: int
    acting: list[User]

    def act_as(self, user: User) -> None:
        self.acting[0] = user


def make_glossary(db, world: World, name: str, owner: User | None = None, **fields):
    glossary = Glossary(
        name=name,
        description="",
        domain_id=fields.pop("domain_id", world.domain_id),
        glossary_owner_id=(owner or world.owner).id,
        **fields,
    )
    db.add(glossary)
    db.commit()
    return glossary


def make_term(db, glossary: Glossary, owner: User, name: str, status: str = "draft"):
    term = BusinessTerm(
        glossary_id=glossary.id,
        name=name,
        definition="d",
        status=status,
        business_term_owner_id=owner.id,
    )
    db.add(term)
    db.commit()
    return term


@pytest.fixture
def db(committed_catalogue) -> Generator:
    with SessionLocal() as session:
        yield session


@pytest.fixture
def world(db) -> Generator[World, None, None]:
    clear_test_database(db.connection())
    users = [
        User(username=name, password="x", email=f"{name}@example.com", role=role)
        for name, role in (("admin", "admin"), ("owner", "guest"), ("other", "guest"))
    ]
    db.add_all(users)
    db.commit()
    domain = Domain(name="Customers", description="", functional_owner_id=users[0].id)
    db.add(domain)
    db.commit()
    # Catalogue maintenance requires an explicit responsibility in this exact domain.
    db.add(
        UserDomainResponsibility(
            user_id=users[1].id, domain_id=domain.id, role="steward"
        )
    )
    db.commit()
    acting = [users[1]]
    world = World(users[0], users[1], users[2], domain.id, acting)
    app.dependency_overrides[get_current_user] = lambda: acting[0]
    try:
        yield world
    finally:
        app.dependency_overrides.clear()


def put_body(glossary: Glossary, **changes) -> dict:
    body = {
        "name": glossary.name,
        "description": glossary.description,
        "domain_id": glossary.domain_id,
        "glossary_owner_id": glossary.glossary_owner_id,
        "status": glossary.status,
        "glossary_parent_id": glossary.glossary_parent_id,
    }
    return {**body, **changes}


def glossary_write(glossary: Glossary, parent_id: int) -> GlossaryWrite:
    # Preserve the glossary's governance settings while testing only its parent move.
    return GlossaryWrite(
        name=glossary.name,
        description=glossary.description,
        domain_id=glossary.domain_id,
        glossary_owner_id=glossary.glossary_owner_id,
        status=glossary.status,
        glossary_parent_id=parent_id,
        allow_incoming_cross_glossary_relationships=glossary.allow_incoming_cross_glossary_relationships,
        allow_outgoing_cross_glossary_relationships=glossary.allow_outgoing_cross_glossary_relationships,
    )


def test_cycles_are_rejected(db, world) -> None:
    a = make_glossary(db, world, "A")
    b = make_glossary(db, world, "B", glossary_parent_id=a.id)
    c = make_glossary(db, world, "C", glossary_parent_id=b.id)

    self_parent = client.put(
        f"/glossaries/{a.id}", json=put_body(a, glossary_parent_id=a.id)
    )
    assert self_parent.status_code == 422
    assert "own parent" in self_parent.json()["detail"]
    for parent in (b, c):
        response = client.put(
            f"/glossaries/{a.id}", json=put_body(a, glossary_parent_id=parent.id)
        )
        assert response.status_code == 422
        assert "descendants" in response.json()["detail"]
    db.refresh(a)
    assert a.glossary_parent_id is None

    valid = client.put(f"/glossaries/{c.id}", json=put_body(c, glossary_parent_id=a.id))
    assert valid.status_code == 200
    assert valid.json()["glossary_parent_id"] == a.id


def test_concurrent_reparenting_cannot_create_glossary_cycle(db, world) -> None:
    a = make_glossary(db, world, "Concurrent A")
    b = make_glossary(db, world, "Concurrent B")
    barrier = Barrier(2)

    def reparent(glossary_id: int, parent_id: int) -> int:
        # Both sessions cache the initial roots before competing for hierarchy locks.
        with SessionLocal() as session:
            glossary = session.get(Glossary, glossary_id)
            assert glossary is not None
            payload = glossary_write(glossary, parent_id)
            barrier.wait(timeout=10)
            try:
                update_glossary(glossary_id, payload, session, world.owner)
                return 200
            except HTTPException as error:
                session.rollback()
                return error.status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(
            executor.map(
                lambda pair: reparent(*pair),
                ((a.id, b.id), (b.id, a.id)),
            )
        )
    assert sorted(outcomes) == [200, 422]

    db.expire_all()
    parents = {
        row.id: row.glossary_parent_id
        for row in db.scalars(select(Glossary).where(Glossary.id.in_((a.id, b.id))))
    }
    for identifier in parents:
        seen: set[int] = set()
        ancestor: int | None = identifier
        while ancestor is not None:
            assert ancestor not in seen
            seen.add(ancestor)
            ancestor = parents[ancestor]


def test_cycle_check_terminates_on_existing_cycle(db, world) -> None:
    a = make_glossary(db, world, "A")
    b = make_glossary(db, world, "B", glossary_parent_id=a.id)
    a.glossary_parent_id = b.id
    db.commit()
    c = make_glossary(db, world, "C")
    response = client.put(
        f"/glossaries/{c.id}", json=put_body(c, glossary_parent_id=a.id)
    )
    assert response.status_code == 200
    assert client.get(f"/glossaries/{a.id}/ancestors").status_code == 200


def test_glossary_ownership_does_not_grant_domain_maintenance(db, world) -> None:
    # The owner can read their glossary, but only the assigned domain steward can edit it.
    glossary = make_glossary(db, world, "Owned by reader", owner=world.other)
    world.act_as(world.other)
    assert client.get(f"/glossaries/{glossary.id}").status_code == 200
    denied = client.put(
        f"/glossaries/{glossary.id}", json=put_body(glossary, description="Denied")
    )
    assert denied.status_code == 403
    db.refresh(glossary)
    assert glossary.description == ""
    world.act_as(world.owner)
    allowed = client.put(
        f"/glossaries/{glossary.id}", json=put_body(glossary, description="Maintained")
    )
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["description"] == "Maintained"


def test_reparenting_requires_authority(db, world) -> None:
    # Parent authority follows its domain, independently of who owns the glossary.
    other_domain = Domain(
        name="Other domain", description="", functional_owner_id=world.other.id
    )
    db.add(other_domain)
    db.commit()
    mine = make_glossary(db, world, "Mine")
    theirs = make_glossary(
        db, world, "Theirs", owner=world.other, domain_id=other_domain.id
    )
    private = make_glossary(
        db,
        world,
        "Hidden",
        owner=world.other,
        status="private",
        domain_id=other_domain.id,
    )
    parent = make_glossary(db, world, "Parent")

    world.act_as(world.other)
    forbidden = client.put(
        f"/glossaries/{mine.id}", json=put_body(mine, glossary_parent_id=theirs.id)
    )
    assert forbidden.status_code == 403

    world.act_as(world.owner)
    assert (
        client.put(
            f"/glossaries/{mine.id}", json=put_body(mine, glossary_parent_id=theirs.id)
        ).status_code
        == 403
    )
    hidden = client.put(
        f"/glossaries/{mine.id}", json=put_body(mine, glossary_parent_id=private.id)
    )
    assert hidden.status_code == 422
    assert hidden.json()["detail"] == "Parent must be an existing glossary"
    assert (
        client.put(
            f"/glossaries/{mine.id}", json=put_body(mine, glossary_parent_id=parent.id)
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/glossaries",
            json={**put_body(mine), "glossary_parent_id": theirs.id},
        ).status_code
        == 403
    )

    world.act_as(world.admin)
    assert (
        client.put(
            f"/glossaries/{mine.id}", json=put_body(mine, glossary_parent_id=theirs.id)
        ).status_code
        == 200
    )


def test_private_glossary_visibility(db, world) -> None:
    public = make_glossary(db, world, "Public")
    private = make_glossary(
        db,
        world,
        "Private",
        owner=world.other,
        status="private",
        glossary_parent_id=public.id,
    )
    inside = make_glossary(
        db, world, "Inside", owner=world.owner, glossary_parent_id=private.id
    )
    term = make_term(db, private, world.other, "Secret")

    # Unassigned readers see public drafts, while private names and ownership counts stay hidden.
    reader = User(
        username="catalogue-reader", password="unused", email="", role="guest"
    )
    db.add(reader)
    db.commit()
    public_draft = make_term(db, public, world.other, "Public draft")
    world.act_as(reader)
    assert [g["id"] for g in client.get("/glossaries").json()] == [public.id, inside.id]
    for suffix in (
        "",
        "/children",
        "/terms",
        "/ancestors",
        "/relationship-types",
        "/relationships",
        "/graph",
    ):
        assert client.get(f"/glossaries/{private.id}{suffix}").status_code == 404
    assert client.get(f"/business-terms/{term.id}").status_code == 404
    assert client.get(f"/business-terms/{public_draft.id}").status_code == 200
    assert [row["id"] for row in client.get("/business-terms").json()] == [
        public_draft.id
    ]
    assert client.get(f"/glossaries/{public.id}/children").json() == []
    crumbs = client.get(f"/glossaries/{inside.id}/ancestors").json()
    assert crumbs["items"] == [] and crumbs["truncated"]
    for kind, query in (("glossary", "Private"), ("business_term", "Secret")):
        result = client.get("/search", params={"q": query, "entity_type": kind})
        assert result.status_code == 200, result.text
        assert result.json()["total"] == 0
    profile = client.get(f"/users/{world.other.id}")
    assert profile.status_code == 200, profile.text
    assert profile.json()["glossaries"]["total"] == 0
    assert profile.json()["business_terms"]["total"] == 1
    assert "Secret" not in profile.text and '"Private"' not in profile.text
    for collection, count in (("glossaries", 0), ("business-terms", 1)):
        page = client.get(
            f"/users/{world.other.id}/owned-entities", params={"collection": collection}
        )
        assert page.status_code == 200, page.text
        assert page.json()["total"] == count
        assert "Secret" not in page.text and '"Private"' not in page.text
    assert (
        client.post(
            "/business-terms",
            json={
                "glossary_id": private.id,
                "name": "Leak",
                "definition": "x",
                "business_term_owner_id": reader.id,
            },
        ).status_code
        == 422
    )
    assert client.delete(f"/glossaries/{private.id}").status_code == 404
    # Personal MCP credentials retain privacy even when a capability searches across domains.
    with pytest.raises(HTTPException) as hidden_term:
        mcp_service.get_business_term(term.id, db, reader)
    assert hidden_term.value.status_code == 404
    gap_query = FindGovernanceGapsInput(entity_types=["glossary"], query="Private")
    assert find_governance_gaps(gap_query, db, reader).pagination.total == 0
    discovery = DiscoveryRepository(reader, RetrievalSettings())
    visible_ids = db.scalars(
        discovery.restrict_glossaries(select(Glossary.id), reader)
    ).all()
    assert private.id not in visible_ids

    # Historical activity is filtered after privacy changes, even when the caller previously visited it.
    db.add_all(
        [
            MarketplaceActivity(
                user_id=reader.id,
                entity_type="glossary",
                entity_id=private.id,
                event_type="view",
            ),
            MarketplaceActivity(
                user_id=reader.id,
                entity_type="business_term",
                entity_id=term.id,
                event_type="view",
            ),
        ]
    )
    db.commit()
    for path in ("/marketplace-activities/recent", "/marketplace-activities/feed"):
        activity = client.get(path)
        assert activity.status_code == 200, activity.text
        assert "Secret" not in activity.text and '"Private"' not in activity.text

    # Any of the three governance responsibilities grants reads in this exact domain.
    for role in ("steward", "lead_data_steward", "data_domain_owner"):
        assignment = UserDomainResponsibility(
            user_id=reader.id, domain_id=world.domain_id, role=role
        )
        db.add(assignment)
        db.commit()
        assert client.get(f"/glossaries/{private.id}").status_code == 200
        assert mcp_service.get_business_term(term.id, db, reader).id == term.id
        assert find_governance_gaps(gap_query, db, reader).pagination.total == 1

        assert client.get(f"/business-terms/{term.id}").status_code == 200
        assert term.id in [row["id"] for row in client.get("/business-terms").json()]
        assert (
            client.get(
                "/search", params={"q": "Secret", "entity_type": "business_term"}
            ).json()["total"]
            == 1
        )
        assert client.get(f"/users/{world.other.id}").json()["glossaries"]["total"] == 1
        db.delete(assignment)
        db.commit()

    # Stewardship elsewhere and ownership of a term do not unlock its containing private glossary.
    foreign = Domain(
        name="Other governance", description="", functional_owner_id=world.admin.id
    )
    db.add(foreign)
    db.commit()
    db.add(
        UserDomainResponsibility(
            user_id=reader.id, domain_id=foreign.id, role="lead_data_steward"
        )
    )
    term.business_term_owner_id = reader.id
    db.commit()
    assert client.get(f"/glossaries/{private.id}").status_code == 404
    assert client.get(f"/business-terms/{term.id}").status_code == 404
    term.business_term_owner_id = world.other.id
    db.commit()

    world.act_as(world.other)
    assert client.get(f"/glossaries/{private.id}").status_code == 200
    assert client.get(f"/glossaries/{private.id}/terms").json()["total"] == 1
    assert client.get(f"/business-terms/{term.id}").status_code == 200

    world.act_as(world.admin)
    assert client.get(f"/glossaries/{private.id}").status_code == 200
    crumbs = client.get(f"/glossaries/{inside.id}/ancestors").json()
    assert [c["name"] for c in crumbs["items"]] == ["Public", "Private"]
    assert crumbs["truncated"] is False


def test_children_and_roots_browsing(db, world) -> None:
    root = make_glossary(db, world, "Root")
    child_b = make_glossary(db, world, "B child", glossary_parent_id=root.id)
    child_a = make_glossary(db, world, "A child", glossary_parent_id=root.id)
    other_root = make_glossary(db, world, "Other root")

    roots = client.get("/glossaries?roots_only=true").json()
    assert [g["id"] for g in roots] == [root.id, other_root.id]
    children = client.get(f"/glossaries/{root.id}/children").json()
    assert [g["id"] for g in children] == [child_a.id, child_b.id]
    assert [g["id"] for g in client.get(f"/glossaries?parent_id={root.id}").json()] == [
        child_b.id,
        child_a.id,
    ]
    crumbs = client.get(f"/glossaries/{child_a.id}/ancestors").json()
    assert crumbs["items"] == [{"id": root.id, "name": "Root", "status": "public"}]


def test_delete_is_refused_while_children_or_terms_exist(db, world) -> None:
    parent = make_glossary(db, world, "Parent")
    child = make_glossary(db, world, "Child", glossary_parent_id=parent.id)
    with_terms = make_glossary(db, world, "With terms")
    make_term(db, with_terms, world.owner, "Term")

    blocked_by_child = client.delete(f"/glossaries/{parent.id}")
    assert blocked_by_child.status_code == 409
    assert "child glossaries" in blocked_by_child.json()["detail"]
    blocked_by_term = client.delete(f"/glossaries/{with_terms.id}")
    assert blocked_by_term.status_code == 409
    assert "business terms" in blocked_by_term.json()["detail"]

    world.act_as(world.other)
    assert client.delete(f"/glossaries/{child.id}").status_code == 403

    world.act_as(world.owner)
    assert client.delete(f"/glossaries/{child.id}").status_code == 204
    assert client.delete(f"/glossaries/{parent.id}").status_code == 204
    db.expire_all()
    assert db.get(Glossary, with_terms.id) is not None
    assert db.query(BusinessTerm).count() == 1


def test_term_browsing_is_paginated_and_filtered(db, world) -> None:
    first = make_glossary(db, world, "First")
    second = make_glossary(db, world, "Second")
    for index in range(5):
        make_term(
            db,
            first,
            world.owner if index % 2 == 0 else world.other,
            f"Term {index}",
            "published" if index < 2 else "draft",
        )
    make_term(db, second, world.owner, "Term 0")

    page = client.get(f"/glossaries/{first.id}/terms?limit=2&offset=2").json()
    assert page["total"] == 5
    assert [t["name"] for t in page["items"]] == ["Term 2", "Term 3"]
    assert (page["offset"], page["limit"]) == (2, 2)

    published = client.get(f"/glossaries/{first.id}/terms?status=published").json()
    assert [t["name"] for t in published["items"]] == ["Term 0", "Term 1"]
    owned = client.get(
        f"/glossaries/{first.id}/terms?owner_id={world.other.id}&status=draft"
    ).json()
    assert [t["name"] for t in owned["items"]] == ["Term 3"]
    assert all(t["glossary_id"] == first.id for t in page["items"])
    assert client.get(f"/glossaries/{first.id}/terms?status=retired").status_code == 422
    assert client.get(f"/glossaries/{first.id}/terms?limit=500").status_code == 422
