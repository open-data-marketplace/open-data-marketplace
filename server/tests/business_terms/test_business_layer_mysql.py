"""Verify reviewed classification, Collection intent and flexible relationships on MySQL."""

import pytest

from app.core.database.session import engine
from app.core.dependencies import get_current_user
from app.glossaries.model import Glossary
from app.main import app
from app.users.model import User
from tests.business_terms.test_business_term_creation_mysql import CreationWorld
from tests.business_terms.test_business_term_creation_mysql import (
    world as creation_world,
)

world = creation_world
pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated migrated MySQL _test database",
)
KINDS = ("business_term", "business_object", "business_attribute")


def create(world: CreationWorld, kind: str, name: str = "Customer"):
    # All kinds share the authorized creation and publication workflow.
    response = world.client.post(
        "/business-terms",
        json={**world.payload(), "name": name, "kind": kind, "status": "published"},
    )
    assert response.status_code == 201, response.text
    return response


def test_ai_bulk_import_persists_both_kinds_as_drafts(world: CreationWorld):
    # A reviewed AI batch uses the same identities, revisions and Collection intent as manual creation.
    response = world.client.post(
        f"/glossaries/{world.glossary.id}/business-terms/bulk",
        json={
            "terms": [
                {
                    "name": "Insurance Policy",
                    "definition": "An agreement defining insurance coverage.",
                    "kind": "business_object",
                },
                {
                    "name": "Policy effective date",
                    "definition": "The date policy coverage begins.",
                    "kind": "business_attribute",
                },
            ]
        },
    )
    assert response.status_code == 201, response.text
    items = response.json()
    assert [item["kind"] for item in items] == [
        "business_object",
        "business_attribute",
    ]
    for item in items:
        assert item["status"] == "draft"
        assert item["published_revision_id"] is None
        read = world.client.get(f"/business-terms/{item['id']}/working")
        assert read.status_code == 200, read.text
        assert read.json()["kind"] == item["kind"]
        assert read.json()["name"] == item["name"]
    collection = world.client.get(f"/glossaries/{world.glossary.id}")
    assert collection.json()["is_collection"] is True
    # Retrying the same names cannot create a second batch, even under a different kind.
    duplicate = world.client.post(
        f"/glossaries/{world.glossary.id}/business-terms/bulk",
        json={
            "terms": [
                {
                    "name": "Insurance Policy",
                    "definition": "A duplicate definition.",
                    "kind": "business_attribute",
                }
            ]
        },
    )
    assert duplicate.status_code == 409, duplicate.text
    listed = world.client.get(f"/business-terms?glossary_id={world.glossary.id}")
    assert len(listed.json()) == 2


def test_reviewed_kind_preserves_identity_and_cde(world: CreationWorld):
    # Published meaning stays unchanged until the exact draft is published.
    created = create(world, "business_term")
    term = created.json()
    cde = world.client.post(
        "/critical-data-elements",
        json={
            "business_term_id": term["id"],
            "criticality": "HIGH",
            "justification": "Customer reporting depends on this definition.",
        },
    )
    assert cde.status_code == 201, cde.text
    changed = world.client.put(
        f"/business-terms/{term['id']}/working",
        json={
            "name": term["name"],
            "definition": term["definition"],
            "kind": "business_attribute",
        },
        headers={"If-Match": created.headers["etag"]},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["kind"] == "business_term"
    draft = world.client.get(f"/business-terms/{term['id']}/working").json()
    assert draft["kind"] == "business_attribute"
    comparison = world.client.get(
        f"/business-terms/{term['id']}/revisions/{term['published_revision_id']}/comparison"
    ).json()
    assert comparison["kind"] == {
        "before": "Business Term",
        "after": "Business Attribute",
    }
    published = world.client.post(
        f"/business-terms/{term['id']}/working/publish",
        json={"revision_id": draft["id"]},
        headers={"If-Match": changed.headers["etag"]},
    )
    assert published.status_code == 200, published.text
    assert published.json()["kind"] == "business_attribute"
    assert published.json()["id"] == term["id"]
    assert (
        world.client.get(f"/critical-data-elements/{cde.json()['id']}").json()[
            "business_term_id"
        ]
        == term["id"]
    )
    # An older editor omitting kind must preserve the selected classification.
    preserved = world.client.put(
        f"/business-terms/{term['id']}/working",
        json={"name": "Renamed", "definition": "Updated"},
        headers={"If-Match": published.headers["etag"]},
    )
    assert preserved.status_code == 200, preserved.text
    assert (
        world.client.get(f"/business-terms/{term['id']}/working").json()["kind"]
        == "business_attribute"
    )
    archived = world.client.post(
        f"/business-terms/{term['id']}/archive",
        headers={"If-Match": preserved.headers["etag"]},
    )
    assert archived.status_code == 200, archived.text
    assert world.client.get("/glossaries?scope=collections").json() == []
    assert world.glossary.id in [
        r["id"]
        for r in world.client.get("/glossaries?scope=collection_management").json()
    ]


@pytest.mark.parametrize("source_kind", KINDS)
@pytest.mark.parametrize("target_kind", KINDS)
def test_all_kind_pairs_share_relationship_types(
    world: CreationWorld, source_kind: str, target_kind: str
):
    # Predicates support every Object, Attribute and general Term combination.
    source = create(world, source_kind, "Source").json()
    target = create(world, target_kind, "Target").json()
    predicate = world.client.post(
        f"/glossaries/{world.glossary.id}/relationship-types",
        json={
            "key": "relates_to",
            "label": "Relates to",
            "description": "Business association",
        },
    )
    assert predicate.status_code == 201, predicate.text
    linked = world.client.post(
        f"/business-terms/{source['id']}/relationships",
        json={
            "relationship_type_id": predicate.json()["id"],
            "object_term_id": target["id"],
        },
    )
    assert linked.status_code == 201, linked.text
    assert linked.json()["object_term_id"] == target["id"]


@pytest.mark.parametrize("public", [False, True])
def test_glossary_overview_includes_empty_glossaries(
    world: CreationWorld, public: bool
):
    # New vocabularies remain discoverable without exposing private Glossaries or empty Collections.
    reader = User(
        username=f"{world.name}-reader",
        password="unused",
        email=f"{world.name}-reader@example.test",
        role="guest",
    )
    empty_collection = Glossary(
        name="Empty Collection",
        description="",
        domain_id=world.glossary.domain_id,
        glossary_owner_id=world.actor.id,
        is_collection=True,
    )
    private_glossary = Glossary(
        name="Private empty Glossary",
        description="",
        domain_id=world.glossary.domain_id,
        glossary_owner_id=world.actor.id,
        status="private",
    )
    world.db.add_all([reader, empty_collection, private_glossary])
    world.db.commit()
    app.dependency_overrides[get_current_user] = lambda: reader
    path = "/public/glossaries" if public else "/glossaries"
    response = world.client.get(
        path, params={"scope": "terms", "domain_id": world.glossary.domain_id}
    )
    assert response.status_code == 200, response.text
    identities = {row["id"] for row in response.json()}
    assert world.glossary.id in identities
    assert empty_collection.id not in identities
    assert private_glossary.id not in identities
    if not public:
        world.actor.role = "guest"
        world.db.commit()
        app.dependency_overrides[get_current_user] = lambda: world.actor
        owned = world.client.get(path, params={"scope": "terms"})
        assert owned.status_code == 200, owned.text
        assert private_glossary.id in {row["id"] for row in owned.json()}


def test_empty_collection_scopes_and_invalid_kind(world: CreationWorld):
    # Explicit empty Collections remain in management and selection, outside content browsing.
    response = world.client.post(
        "/glossaries",
        json={
            "name": "Empty Collection",
            "description": "",
            "domain_id": world.glossary.domain_id,
            "glossary_owner_id": world.actor.id,
            "is_collection": True,
        },
    )
    assert response.status_code == 201, response.text
    identity = response.json()["id"]
    assert identity in [
        r["id"]
        for r in world.client.get("/glossaries?scope=collection_management").json()
    ]
    assert identity not in [
        r["id"] for r in world.client.get("/glossaries?scope=collections").json()
    ]
    assert identity in [r["id"] for r in world.client.get("/glossaries").json()]
    create(world, "business_term", "General")
    layer = create(world, "business_object").json()
    assert [
        r["id"]
        for r in world.client.get(
            "/business-terms?kinds=business_object&limit=1"
        ).json()
    ] == [layer["id"]]
    for scope in ("terms", "collections"):
        assert world.glossary.id in [
            r["id"] for r in world.client.get(f"/glossaries?scope={scope}").json()
        ]
    invalid = world.client.post(
        "/business-terms",
        json={**world.payload(), "kind": ["business_object", "business_attribute"]},
    )
    assert invalid.status_code == 422
    # Anonymous browsing applies the same kind scopes without exposing drafts or private contents.
    public = world.client.get("/public/business-terms?kinds=business_object").json()
    assert [row["id"] for row in public] == [layer["id"]]
    public_collections = world.client.get("/public/glossaries?scope=collections")
    assert public_collections.status_code == 200, public_collections.text
    assert identity not in [row["id"] for row in public_collections.json()]
    assert world.glossary.id in [row["id"] for row in public_collections.json()]
    # Being the creator does not grant catalogue editing outside the governance rules.
    world.actor.role = "guest"
    world.db.commit()
    denied = world.client.put(
        f"/business-terms/{layer['id']}/working",
        json={
            "name": "Customer",
            "definition": "Meaning",
            "kind": "business_attribute",
        },
        headers={"If-Match": f'"{layer["row_version"]}"'},
    )
    assert denied.status_code == 403
