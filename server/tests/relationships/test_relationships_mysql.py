"""Relationship type and typed relationship behavior against a real, isolated PostgreSQL 8 database.

Skipped unless DB_NAME ends with "_test" because the fixture empties the tables.
"""

import sys
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.assets.default_metamodel import seed_default_metamodel
from app.business_terms.models.term import BusinessTerm
from app.classifications.reference_data import initialize_classifications
from app.core.database.session import SessionLocal, engine, get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.main import app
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
    glossary_a: int
    glossary_b: int
    glossary_private: int
    acting: list[User]

    def act_as(self, user: User) -> None:
        self.acting[0] = user


@pytest.fixture
def db(
    mysql_catalogue, monkeypatch: pytest.MonkeyPatch
) -> Generator[Session, None, None]:
    # Relationship scenarios curate a complete catalogue without erasing other suites' history.
    catalogue, _ = mysql_catalogue
    factory = sessionmaker(catalogue, expire_on_commit=False)
    monkeypatch.setattr(sys.modules[__name__], "SessionLocal", factory)

    def database() -> Generator[Session, None, None]:
        with factory() as session:
            yield session

    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = database
    try:
        with factory() as session:
            yield session
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


@pytest.fixture
def world(db) -> Generator[World, None, None]:
    clear_test_database(db.connection())
    seed_default_metamodel(db.connection())
    initialize_classifications(db.connection())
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
            user_id=users[1].id, domain_id=domain.id, role="lead_data_steward"
        )
    )
    db.commit()
    glossaries = [
        Glossary(
            name=name,
            description="",
            domain_id=domain.id,
            glossary_owner_id=users[2 if name == "P" else 1].id,
        )
        for name in ("A", "B", "P")
    ]
    # Private content has its own steward; that user remains unauthorized in the public domain.
    private_domain = Domain(
        name="Restricted", description="", functional_owner_id=users[2].id
    )
    db.add(private_domain)
    db.flush()
    db.add(
        UserDomainResponsibility(
            user_id=users[2].id, domain_id=private_domain.id, role="lead_data_steward"
        )
    )
    glossaries[2].domain_id = private_domain.id
    glossaries[2].status = "private"
    db.add_all(glossaries)
    db.commit()
    acting = [users[1]]
    app.dependency_overrides[get_current_user] = lambda: acting[0]
    try:
        yield World(
            users[0],
            users[1],
            users[2],
            glossaries[0].id,
            glossaries[1].id,
            glossaries[2].id,
            acting,
        )
    finally:
        app.dependency_overrides.clear()


def create_term(world: World, glossary_id: int, name: str, **extra):
    response = client.post(
        "/business-terms",
        json={
            "glossary_id": glossary_id,
            "name": name,
            "definition": "d",
            "business_term_owner_id": world.owner.id,
            "status": "published",
        }
        | extra,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def make_type(glossary_id: int, key: str = "related_to", **extra):
    response = client.post(
        f"/glossaries/{glossary_id}/relationship-types",
        json={"key": key, "label": key, "description": key, **extra},
    )
    assert response.status_code == 201, response.text
    return response.json()


def link(subject: int, type_id: int, obj: int):
    return client.post(
        f"/business-terms/{subject}/relationships",
        json={"relationship_type_id": type_id, "object_term_id": obj},
    )


def publish(term_id: int) -> None:
    term = client.get(f"/business-terms/{term_id}")
    response = client.post(
        f"/business-terms/{term_id}/working/publish",
        json={"revision_id": term.json()["working_revision_id"]},
        headers={"If-Match": term.headers["ETag"]},
    )
    assert response.status_code == 200, response.text


def listing(term_id: int, **params):
    response = client.get(f"/business-terms/{term_id}/relationships", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_type_management_permissions_and_rules(world) -> None:
    created = make_type(world.glossary_a, hierarchical=True)
    assert created["acyclic"] is True and created["state"] == "active"
    url = f"/glossaries/{world.glossary_a}/relationship-types"

    dup = client.post(url, json={"key": "related_to", "label": "x", "description": "x"})
    assert dup.status_code == 409
    bad = client.post(url, json={"key": "Bad Key", "label": "x", "description": "x"})
    assert bad.status_code == 422
    for missing in ({}, {"description": "   "}):
        assert (
            client.post(
                url, json={"key": "nodesc", "label": "x", **missing}
            ).status_code
            == 422
        )
    contradictory = client.post(
        url, json={"key": "c", "label": "x", "acyclic": True, "allow_self": True}
    )
    assert contradictory.status_code == 422

    world.act_as(world.other)
    assert (
        client.post(
            url, json={"key": "k", "label": "k", "description": "k"}
        ).status_code
        == 403
    )
    assert client.get(url).status_code == 200
    world.act_as(world.owner)
    private_url = f"/glossaries/{world.glossary_private}/relationship-types"
    assert client.get(private_url).status_code == 404

    world.act_as(world.admin)
    assert (
        client.post(
            url, json={"key": "adm", "label": "k", "description": "k"}
        ).status_code
        == 201
    )

    world.act_as(world.owner)
    body = {"label": "Renamed", "description": "Renamed type", "hierarchical": True}
    path = f"{url}/{created['id']}"
    assert client.put(path, json=body).status_code == 428
    assert client.put(path, json=body, headers={"If-Match": '"99"'}).status_code == 412
    ok = client.put(
        path, json=body, headers={"If-Match": f'"{created["row_version"]}"'}
    )
    assert ok.status_code == 200 and ok.json()["label"] == "Renamed"


def test_relationship_is_a_draft_until_term_is_published(world) -> None:
    a = create_term(world, world.glossary_a, "Customer")
    b = create_term(world, world.glossary_a, "Account")
    kind = make_type(world.glossary_a)
    created = link(a, kind["id"], b)
    assert created.status_code == 201, created.text
    assert created.json()["state"] == "draft"
    assert created.json()["owning_glossary_id"] == world.glossary_a

    assert len(listing(a)) == 1
    world.act_as(world.other)
    assert listing(a) == []
    assert listing(b, direction="incoming") == []

    world.act_as(world.owner)
    publish(a)
    world.act_as(world.other)
    visible = listing(a)
    assert [r["state"] for r in visible] == ["published"]
    incoming = listing(b, direction="incoming")
    assert (
        incoming[0]["direction"] == "incoming" and incoming[0]["subject_term_id"] == a
    )
    assert listing(b, direction="outgoing") == []


def test_discarding_working_revision_drops_drafts(world) -> None:
    a = create_term(world, world.glossary_a, "Customer")
    b = create_term(world, world.glossary_a, "Account")
    kind = make_type(world.glossary_a)
    assert link(a, kind["id"], b).status_code == 201
    term = client.get(f"/business-terms/{a}")
    discarded = client.delete(
        f"/business-terms/{a}/working", headers={"If-Match": term.headers["ETag"]}
    )
    assert discarded.status_code == 200
    assert listing(a) == []


def test_published_relationship_is_protected_and_retired_on_publish(world) -> None:
    a = create_term(world, world.glossary_a, "Customer")
    b = create_term(world, world.glossary_a, "Account")
    kind = make_type(world.glossary_a)
    rel = link(a, kind["id"], b).json()
    publish(a)
    path = f"/business-terms/{a}/relationships/{rel['id']}"
    current = client.get(path)
    etag = current.headers["ETag"]
    body = {"relationship_type_id": kind["id"], "object_term_id": b}

    assert client.put(path, json=body, headers={"If-Match": etag}).status_code == 409
    assert client.delete(path, headers={"If-Match": etag}).status_code == 409
    assert client.post(f"{path}/retire").status_code == 428

    retired = client.post(f"{path}/retire", headers={"If-Match": etag})
    assert retired.status_code == 200 and retired.json()["pending_retirement"] is True
    world.act_as(world.other)
    assert [r["state"] for r in listing(a)] == ["published"]

    world.act_as(world.owner)
    publish(a)
    assert listing(a) == []
    history = listing(a, include_retired=True)
    assert history[0]["state"] == "retired" and history[0]["retired_revision_id"]
    # A retired assertion no longer blocks a fresh one.
    assert link(a, kind["id"], b).status_code == 201


def test_endpoint_permissions(world) -> None:
    a = create_term(world, world.glossary_a, "Customer")
    b = create_term(world, world.glossary_a, "Account")
    kind = make_type(world.glossary_a)
    world.act_as(world.other)
    assert link(a, kind["id"], b).status_code == 403
    world.act_as(world.admin)
    assert link(a, kind["id"], b).status_code == 201
    world.act_as(world.owner)
    rel = listing(a)[0]
    c = create_term(world, world.glossary_a, "Party")
    assert (
        client.get(f"/business-terms/{b}/relationships/{rel['id']}").status_code == 200
    )
    wrong = client.get(f"/business-terms/{c}/relationships/{rel['id']}")
    assert wrong.status_code == 404


@pytest.mark.parametrize(
    "concept_kind", ["business_term", "business_object", "business_attribute"]
)
def test_contextual_criticality_replacement_preserves_published_history(
    world, concept_kind
) -> None:
    # One target keeps independent classifications in different source contexts.
    person = create_term(world, world.glossary_a, "Customer Address", kind=concept_kind)
    company = create_term(
        world, world.glossary_a, "Corporate Address", kind="business_object"
    )
    street = create_term(
        world, world.glossary_a, "Street Name", kind="business_attribute"
    )
    type_id = make_type(world.glossary_a)["id"]
    original = link(person, type_id, street).json()
    other = link(company, type_id, street).json()
    assert original["is_critical"] is False
    publish(person)
    publish(company)
    path = f"/business-terms/{person}/relationships/{original['id']}"
    current = client.get(path)
    body = {
        "relationship_type_id": type_id,
        "object_term_id": street,
        "is_critical": True,
    }
    assert client.put(path, json=body).status_code == 428
    changed = client.put(path, json=body, headers={"If-Match": current.headers["ETag"]})
    assert changed.status_code == 200, changed.text
    draft = changed.json()
    assert draft["id"] != original["id"] and draft["state"] == "draft"
    assert (
        draft["is_critical"] is True
        and draft["replaces_relationship_id"] == original["id"]
    )
    assert (
        draft["subject_kind"] == concept_kind
        and draft["object_kind"] == "business_attribute"
    )
    assert link(person, type_id, street).status_code == 409
    assert (
        client.put(
            path, json=body, headers={"If-Match": current.headers["ETag"]}
        ).status_code
        == 412
    )
    # Readers still see only the original flag; pending criticality cannot leak through incoming reads.
    world.act_as(world.other)
    assert [row["is_critical"] for row in listing(person)] == [False]
    assert {
        row["id"]: row["is_critical"] for row in listing(street, direction="incoming")
    } == {
        original["id"]: False,
        other["id"]: False,
    }
    assert (
        client.put(
            path, json=body, headers={"If-Match": changed.headers["ETag"]}
        ).status_code
        == 403
    )
    world.act_as(world.owner)
    # A criticality-only draft remains editable with its own ETag and keeps the same endpoints.
    draft_path = f"/business-terms/{person}/relationships/{draft['id']}"
    edited = client.put(
        draft_path, json=body, headers={"If-Match": changed.headers["ETag"]}
    )
    assert edited.status_code == 200, edited.text
    publish(person)
    world.act_as(world.other)
    incoming = listing(street, direction="incoming")
    assert {row["subject_term_id"]: row["is_critical"] for row in incoming} == {
        person: True,
        company: False,
    }
    world.act_as(world.owner)
    historical = client.get(path).json()
    assert historical["state"] == "retired" and historical["is_critical"] is False
    assert (
        historical["retired_revision_id"]
        == client.get(draft_path).json()["introduced_revision_id"]
    )
    # The canonical target and formal CDE governance are untouched.
    assert client.get(f"/business-terms/{street}").json()["name"] == "Street Name"
    assert (
        client.get(f"/business-terms/{street}/critical-data-elements").json()["total"]
        == 0
    )
    # A later review can reverse the designation without losing either earlier assertion.
    latest = client.get(draft_path)
    reversed_change = client.put(
        draft_path,
        json=body | {"is_critical": False},
        headers={"If-Match": latest.headers["ETag"]},
    )
    assert reversed_change.status_code == 200, reversed_change.text
    publish(person)
    assert listing(person)[0]["is_critical"] is False
    assert client.get(draft_path).json()["is_critical"] is True


def test_draft_criticality_accepts_yes_and_preserves_omitted_update(world) -> None:
    # Older callers may edit a target without submitting the newer contextual classification.
    source = create_term(world, world.glossary_a, "Customer Address")
    target = create_term(world, world.glossary_a, "Street Name")
    type_id = make_type(world.glossary_a)["id"]
    body = {
        "relationship_type_id": type_id,
        "object_term_id": target,
        "is_critical": True,
    }
    created = client.post(f"/business-terms/{source}/relationships", json=body)
    assert created.status_code == 201 and created.json()["is_critical"] is True
    path = f"/business-terms/{source}/relationships/{created.json()['id']}"
    legacy = client.put(
        path,
        json={"relationship_type_id": type_id, "object_term_id": target},
        headers={"If-Match": created.headers["ETag"]},
    )
    assert legacy.status_code == 200 and legacy.json()["is_critical"] is True
    changed = client.put(
        path,
        json=body | {"is_critical": False},
        headers={"If-Match": legacy.headers["ETag"]},
    )
    assert changed.status_code == 200 and changed.json()["is_critical"] is False


@pytest.mark.parametrize("cancel", ["remove", "restore", "discard"])
def test_cancelling_criticality_edit_restores_original_connection(
    world, cancel
) -> None:
    # Every existing cancellation path must release the replacement before restoring uniqueness.
    source = create_term(world, world.glossary_a, "Customer")
    target = create_term(world, world.glossary_a, "Address")
    type_id = make_type(world.glossary_a)["id"]
    original = link(source, type_id, target).json()
    publish(source)
    path = f"/business-terms/{source}/relationships/{original['id']}"
    current = client.get(path)
    changed = client.put(
        path,
        json={
            "relationship_type_id": type_id,
            "object_term_id": target,
            "is_critical": True,
        },
        headers={"If-Match": current.headers["ETag"]},
    )
    assert changed.status_code == 200, changed.text
    if cancel == "remove":
        result = client.delete(
            f"/business-terms/{source}/relationships/{changed.json()['id']}",
            headers={"If-Match": changed.headers["ETag"]},
        )
    elif cancel == "restore":
        current = client.get(path)
        result = client.post(
            f"{path}/restore", headers={"If-Match": current.headers["ETag"]}
        )
    else:
        term = client.get(f"/business-terms/{source}")
        result = client.delete(
            f"/business-terms/{source}/working",
            headers={"If-Match": term.headers["ETag"]},
        )
    assert result.status_code in (200, 204), result.text
    remaining = listing(source)
    assert len(remaining) == 1
    assert remaining[0]["id"] == original["id"]
    assert (
        remaining[0]["is_critical"] is False
        and remaining[0]["pending_retirement"] is False
    )
    # Cancelling must not leave the original triple reserved by a deleted draft.
    current = client.get(path)
    assert (
        client.put(
            path,
            json={
                "relationship_type_id": type_id,
                "object_term_id": target,
                "is_critical": True,
            },
            headers={"If-Match": current.headers["ETag"]},
        ).status_code
        == 200
    )


def test_cross_glossary_targets_and_visibility(world) -> None:
    a = create_term(world, world.glossary_a, "Customer")
    other = create_term(world, world.glossary_b, "Customer")
    with SessionLocal() as db:
        source = db.get(Glossary, world.glossary_a)
        target = db.get(Glossary, world.glossary_b)
        assert source is not None
        assert target is not None
        source.allow_outgoing_cross_glossary_relationships = True
        target.allow_incoming_cross_glossary_relationships = True
        db.commit()
    kind = make_type(world.glossary_a)
    made = link(a, kind["id"], other)
    assert made.status_code == 201
    assert made.json()["owning_glossary_id"] == world.glossary_a
    assert made.json()["object_glossary_id"] == world.glossary_b
    assert link(a, kind["id"], 999_999).status_code == 422

    foreign = make_type(world.glossary_b, key="other_type")
    assert link(a, foreign["id"], other).status_code == 422

    # Source-domain governance does not reveal private targets in a different domain.
    world.act_as(world.other)
    secret = create_term(
        world, world.glossary_private, "Secret", business_term_owner_id=world.other.id
    )
    world.act_as(world.owner)
    assert link(a, kind["id"], secret).status_code == 422
    world.act_as(world.admin)
    assert link(a, kind["id"], secret).status_code == 422
    with SessionLocal() as db:
        private_glossary = db.get(Glossary, world.glossary_private)
        assert private_glossary is not None
        private_glossary.allow_incoming_cross_glossary_relationships = True
        db.commit()
    assert link(a, kind["id"], secret).status_code == 201


def test_relationship_target_search_and_creation_obey_both_settings(world, db) -> None:
    source_id = create_term(world, world.glossary_a, "Source")
    target_id = create_term(world, world.glossary_b, "Alpha target")
    type_id = make_type(world.glossary_a)["id"]
    source_target_id = create_term(world, world.glossary_a, "Same-glossary target")

    source_glossary = db.get(Glossary, world.glossary_a)
    assert source_glossary is not None
    second_target_glossary = Glossary(
        name="C",
        description="Second eligible glossary",
        domain_id=source_glossary.domain_id,
        glossary_owner_id=world.owner.id,
    )
    db.add(second_target_glossary)
    db.commit()
    second_target_glossary_id = second_target_glossary.id

    targets = client.get(
        "/glossaries/relationship-targets",
        params={"source_glossary_id": world.glossary_a},
    )
    assert targets.status_code == 200
    assert targets.json() == []

    params = {
        "source_term_id": source_id,
        "target_glossary_id": world.glossary_b,
        "relationship_type_id": type_id,
        "q": "Target",
    }
    assert (
        client.get("/business-terms/relationship-targets", params=params).status_code
        == 422
    )
    assert link(source_id, type_id, target_id).status_code == 422

    target_glossary = db.get(Glossary, world.glossary_b)
    assert source_glossary is not None
    assert target_glossary is not None
    source_glossary.allow_outgoing_cross_glossary_relationships = True
    db.commit()
    assert [
        item["id"]
        for item in client.get(
            "/glossaries/relationship-targets",
            params={"source_glossary_id": world.glossary_a},
        ).json()
    ] == []
    assert (
        client.get("/business-terms/relationship-targets", params=params).status_code
        == 422
    )

    target_glossary.allow_incoming_cross_glossary_relationships = True
    second_target_glossary.allow_incoming_cross_glossary_relationships = True
    db.commit()
    second_target_id = create_term(world, second_target_glossary_id, "Beta target")
    third_target_id = create_term(world, world.glossary_b, "Gamma target")
    archived_target_id = create_term(
        world, second_target_glossary_id, "Archived target"
    )
    archived_target = db.get(BusinessTerm, archived_target_id)
    assert archived_target is not None
    archived_target.archived = True
    db.commit()
    targets = client.get(
        "/glossaries/relationship-targets",
        params={"source_glossary_id": world.glossary_a, "q": "C"},
    )
    assert targets.status_code == 200
    assert [item["id"] for item in targets.json()] == [second_target_glossary_id]
    all_eligible = client.get(
        "/glossaries/relationship-targets",
        params=[
            ("source_glossary_id", world.glossary_a),
            ("exclude_ids", str(second_target_glossary_id)),
        ],
    )
    assert [item["id"] for item in all_eligible.json()] == [world.glossary_b]
    assert all_eligible.json()[0]["business_term_count"] == 2
    terms = client.get(
        "/business-terms/relationship-targets",
        params=[
            ("source_term_id", source_id),
            ("target_glossary_id", world.glossary_b),
            ("target_glossary_id", second_target_glossary_id),
            ("target_glossary_id", world.glossary_b),
            ("relationship_type_id", type_id),
            ("q", "target"),
            ("limit", "1"),
            ("offset", "1"),
        ],
    )
    assert terms.status_code == 200
    assert [item["id"] for item in terms.json()] == [second_target_id]
    assert terms.json()[0]["glossary_id"] == second_target_glossary_id
    combined_terms = client.get(
        "/business-terms/relationship-targets",
        params=[
            ("source_term_id", source_id),
            ("target_glossary_id", world.glossary_b),
            ("target_glossary_id", second_target_glossary_id),
            ("q", "target"),
            ("limit", "20"),
        ],
    )
    assert [item["id"] for item in combined_terms.json()] == [
        target_id,
        second_target_id,
        third_target_id,
        source_target_id,
    ]
    archived_terms = client.get(
        "/business-terms/relationship-targets",
        params=[
            ("source_term_id", source_id),
            ("target_glossary_id", world.glossary_b),
            ("target_glossary_id", second_target_glossary_id),
            ("q", "target"),
            ("archived", "true"),
        ],
    )
    assert [item["id"] for item in archived_terms.json()] == [archived_target_id]
    rejected_glossaries = client.get(
        "/business-terms/relationship-targets",
        params=[
            ("source_term_id", source_id),
            ("target_glossary_id", world.glossary_private),
        ],
    )
    assert rejected_glossaries.status_code == 422
    missing_glossary = client.get(
        "/business-terms/relationship-targets",
        params=[
            ("source_term_id", source_id),
            ("target_glossary_id", 999999),
        ],
    )
    assert missing_glossary.status_code == 422
    assert link(source_id, type_id, target_id).status_code == 201

    target_glossary.allow_incoming_cross_glossary_relationships = False
    db.commit()
    another_target = create_term(world, world.glossary_b, "Another target")
    assert link(source_id, type_id, another_target).status_code == 422
    assert len(listing(source_id)) == 1


def test_duplicates_and_self_links(world) -> None:
    a = create_term(world, world.glossary_a, "Customer")
    b = create_term(world, world.glossary_a, "Account")
    kind = make_type(world.glossary_a)
    assert link(a, kind["id"], b).status_code == 201
    assert link(a, kind["id"], b).status_code == 409
    selfy = make_type(world.glossary_a, key="selfy", allow_self=True)
    assert link(a, selfy["id"], a).status_code == 201


def test_self_link_rejected_by_default(world) -> None:
    a = create_term(world, world.glossary_a, "Customer")
    kind = make_type(world.glossary_a)
    assert link(a, kind["id"], a).status_code == 422


def test_concurrent_duplicates_yield_one_assertion(world) -> None:
    a = create_term(world, world.glossary_a, "Customer")
    b = create_term(world, world.glossary_a, "Account")
    kind = make_type(world.glossary_a)

    def attempt(_: int) -> int:
        return (
            TestClient(app)
            .post(
                f"/business-terms/{a}/relationships",
                json={"relationship_type_id": kind["id"], "object_term_id": b},
            )
            .status_code
        )

    with ThreadPoolExecutor(6) as pool:
        codes = sorted(pool.map(attempt, range(6)))
    assert codes == [201] + [409] * 5
    assert len(listing(a)) == 1


def test_hierarchy_rejects_cycles(world) -> None:
    ids = [create_term(world, world.glossary_a, n) for n in "ABC"]
    a, b, c = ids
    kind = make_type(world.glossary_a, key="broader", hierarchical=True)
    assert link(a, kind["id"], b).status_code == 201
    assert link(b, kind["id"], c).status_code == 201
    assert link(c, kind["id"], a).status_code == 422
    assert link(b, kind["id"], a).status_code == 422
    assert link(a, kind["id"], a).status_code == 422
    # Unconstrained types may form cycles.
    loose = make_type(world.glossary_a, key="loose")
    assert link(a, loose["id"], b).status_code == 201
    assert link(b, loose["id"], a).status_code == 201


def test_concurrent_opposite_hierarchy_links_cannot_form_a_cycle(world) -> None:
    a = create_term(world, world.glossary_a, "A")
    b = create_term(world, world.glossary_a, "B")
    kind = make_type(world.glossary_a, key="broader", hierarchical=True)

    def attempt(pair: tuple[int, int]) -> int:
        return (
            TestClient(app)
            .post(
                f"/business-terms/{pair[0]}/relationships",
                json={"relationship_type_id": kind["id"], "object_term_id": pair[1]},
            )
            .status_code
        )

    with ThreadPoolExecutor(2) as pool:
        codes = sorted(pool.map(attempt, [(a, b), (b, a)]))
    assert codes == [201, 422]


def test_archival_blocks_new_assertions(world) -> None:
    a = create_term(world, world.glossary_a, "Customer")
    b = create_term(world, world.glossary_a, "Account")
    kind = make_type(world.glossary_a)

    archived = client.post(
        f"/business-terms/{b}/archive",
        headers={"If-Match": client.get(f"/business-terms/{b}").headers["ETag"]},
    )
    assert archived.status_code == 200
    assert link(a, kind["id"], b).status_code == 409
    assert link(b, kind["id"], a).status_code == 409

    retired = client.post(
        f"/glossaries/{world.glossary_a}/relationship-types/{kind['id']}/retire",
        headers={"If-Match": f'"{kind["row_version"]}"'},
    )
    assert retired.status_code == 200
    c = create_term(world, world.glossary_a, "Other")
    assert link(a, kind["id"], c).status_code == 409


def test_type_constraints_freeze_once_in_use_and_glossary_delete_blocked(world) -> None:
    a = create_term(world, world.glossary_a, "Customer")
    b = create_term(world, world.glossary_a, "Account")
    kind = make_type(world.glossary_a)
    assert link(a, kind["id"], b).status_code == 201
    path = f"/glossaries/{world.glossary_a}/relationship-types/{kind['id']}"
    etag = client.get(path).headers["ETag"]
    body = {"label": "x", "description": "x", "hierarchical": True}
    assert client.put(path, json=body, headers={"If-Match": etag}).status_code == 409
    assert client.delete(f"/glossaries/{world.glossary_a}").status_code == 409


def test_publish_fails_when_object_archived_in_meantime(world) -> None:
    a = create_term(world, world.glossary_a, "Customer")
    b = create_term(world, world.glossary_a, "Account")
    kind = make_type(world.glossary_a)
    assert link(a, kind["id"], b).status_code == 201
    client.post(
        f"/business-terms/{b}/archive",
        headers={"If-Match": client.get(f"/business-terms/{b}").headers["ETag"]},
    )
    term = client.get(f"/business-terms/{a}")
    response = client.post(
        f"/business-terms/{a}/working/publish",
        json={"revision_id": term.json()["working_revision_id"]},
        headers={"If-Match": term.headers["ETag"]},
    )
    assert response.status_code == 409


def test_stale_publish_after_relationship_change_is_rejected(world) -> None:
    a = create_term(world, world.glossary_a, "Customer")
    b = create_term(world, world.glossary_a, "Account")
    c = create_term(world, world.glossary_a, "Party")
    kind = make_type(world.glossary_a)
    assert link(a, kind["id"], b).status_code == 201
    term = client.get(f"/business-terms/{a}")
    assert link(a, kind["id"], c).status_code == 201
    stale = client.post(
        f"/business-terms/{a}/working/publish",
        json={"revision_id": term.json()["working_revision_id"]},
        headers={"If-Match": term.headers["ETag"]},
    )
    assert stale.status_code == 412


def test_revision_delta_endpoint(world) -> None:
    a = create_term(world, world.glossary_a, "Customer")
    b = create_term(world, world.glossary_a, "Account")
    kind = make_type(world.glossary_a)
    link(a, kind["id"], b)
    working = client.get(f"/business-terms/{a}").json()["working_revision_id"]
    delta = client.get(f"/business-terms/{a}/revisions/{working}/relationships")
    assert delta.status_code == 200 and len(delta.json()) == 1
    publish(a)
    delta = client.get(f"/business-terms/{a}/revisions/{working}/relationships")
    assert [r["state"] for r in delta.json()] == ["published"]


def test_glossary_overview_filters_pagination_and_visibility(world) -> None:
    # This overview includes a cross-glossary assertion permitted by both stewards.
    with SessionLocal() as db:
        source = db.get(Glossary, world.glossary_a)
        target = db.get(Glossary, world.glossary_b)
        assert source is not None and target is not None
        source.allow_outgoing_cross_glossary_relationships = True
        target.allow_incoming_cross_glossary_relationships = True
        db.commit()
    a = create_term(world, world.glossary_a, "Customer")
    b = create_term(world, world.glossary_a, "Account")
    foreign = create_term(world, world.glossary_b, "Party")
    owns = make_type(world.glossary_a, key="owns")
    kin = make_type(world.glossary_a, key="kin")
    assert link(a, owns["id"], b).status_code == 201
    assert link(a, kin["id"], foreign).status_code == 201
    publish(a)
    url = f"/glossaries/{world.glossary_a}/relationships"

    page = client.get(url, params={"limit": 1}).json()
    assert page["total"] == 2 and len(page["items"]) == 1
    assert all(i["direction"] == "outgoing" for i in client.get(url).json()["items"])
    by_type = client.get(url, params={"relationship_type_id": owns["id"]}).json()
    assert [i["object_name"] for i in by_type["items"]] == ["Account"]
    by_target = client.get(url, params={"target": "part"}).json()
    assert [i["object_name"] for i in by_target["items"]] == ["Party"]
    by_subject = client.get(url, params={"subject": "zzz"}).json()
    assert by_subject["total"] == 0

    # Seen from the target's glossary the cross-glossary assertion is incoming.
    incoming = client.get(
        f"/glossaries/{world.glossary_b}/relationships",
        params={"direction": "incoming"},
    ).json()
    assert [(i["direction"], i["owning_glossary_id"]) for i in incoming["items"]] == [
        ("incoming", world.glossary_a)
    ]
    assert (
        client.get(
            f"/glossaries/{world.glossary_b}/relationships",
            params={"direction": "outgoing"},
        ).json()["total"]
        == 0
    )

    link(b, owns["id"], a)
    assert client.get(url, params={"state": "draft"}).json()["total"] == 1
    world.act_as(world.other)
    assert client.get(url, params={"state": "draft"}).json()["total"] == 0
    assert client.get(url).json()["total"] == 2
    world.act_as(world.owner)
    private = client.get(f"/glossaries/{world.glossary_private}/relationships")
    assert private.status_code == 404


def test_term_search_for_target_picker(world) -> None:
    create_term(world, world.glossary_a, "Customer")
    create_term(world, world.glossary_b, "Customer segment")
    archived = create_term(world, world.glossary_a, "Customer archive")
    client.post(
        f"/business-terms/{archived}/archive",
        headers={"If-Match": client.get(f"/business-terms/{archived}").headers["ETag"]},
    )
    found = client.get("/business-terms", params={"q": "custom", "archived": "false"})
    assert [t["name"] for t in found.json()] == ["Customer", "Customer segment"]
    assert client.get("/business-terms", params={"q": "100%"}).json() == []
