"""Term identity and revision behavior against a real, isolated PostgreSQL 8 database.

Skipped unless DB_NAME ends with "_test" because the fixture empties the tables.
"""

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.business_terms.models.revision import (
    BusinessTermRevision,
)
from app.core.database.session import SessionLocal, engine
from app.core.dependencies import get_current_user
from app.data_products.model import (
    DataProduct,
    DataProductBusinessTerm,
)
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
    acting: list[User]

    def act_as(self, user: User) -> None:
        self.acting[0] = user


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
            user_id=users[1].id, domain_id=domain.id, role="lead_data_steward"
        )
    )
    db.commit()
    glossaries = [
        Glossary(
            name=name,
            description="",
            domain_id=domain.id,
            glossary_owner_id=users[1].id,
        )
        for name in ("A", "B")
    ]
    db.add_all(glossaries)
    db.commit()
    acting = [users[1]]
    app.dependency_overrides[get_current_user] = lambda: acting[0]
    try:
        yield World(
            users[0], users[1], users[2], glossaries[0].id, glossaries[1].id, acting
        )
    finally:
        app.dependency_overrides.clear()


def create_term(world: World, glossary_id: int, name: str = "Customer", **extra):
    response = client.post(
        "/business-terms",
        json={
            "glossary_id": glossary_id,
            "name": name,
            "definition": "first",
            "business_term_owner_id": world.owner.id,
            **extra,
        },
    )
    assert response.status_code == 201, response.text
    return response


def save_draft(term_id: int, etag: str, **changes):
    body = {"name": "Customer", "definition": "second", "properties": [], **changes}
    return client.put(
        f"/business-terms/{term_id}/working", json=body, headers={"If-Match": etag}
    )


def test_published_and_working_draft_coexist(world) -> None:
    created = create_term(world, world.glossary_a, status="published")
    term_id = created.json()["id"]
    assert created.headers["ETag"] == f'"{created.json()["row_version"]}"'
    assert created.json()["published_revision_id"] is not None

    draft = save_draft(
        term_id, created.headers["ETag"], definition="DRAFT TEXT", change_reason="wip"
    )
    assert draft.status_code == 200
    body = draft.json()
    assert body["working_revision_id"] is not None
    assert body["published_revision_id"] == created.json()["published_revision_id"]

    # Ordinary reads keep serving published meaning, never the working draft.
    for path in (f"/business-terms/{term_id}", f"/business-terms/{term_id}/published"):
        read = client.get(path)
        assert read.json()["definition"] == "first"
    listed = client.get(f"/glossaries/{world.glossary_a}/terms").json()["items"]
    assert [t["definition"] for t in listed] == ["first"]

    # Only managers can see the draft or unpublished revisions.
    assert client.get(f"/business-terms/{term_id}/working").json()["definition"] == (
        "DRAFT TEXT"
    )
    world.act_as(world.other)
    assert client.get(f"/business-terms/{term_id}/working").status_code == 403
    visible = client.get(f"/business-terms/{term_id}/revisions").json()
    assert [r["state"] for r in visible] == ["published"]
    assert client.get(f"/business-terms/{term_id}").json()["definition"] == "first"
    hidden = body["working_revision_id"]
    assert (
        client.get(f"/business-terms/{term_id}/revisions/{hidden}").status_code == 404
    )


def test_publish_requires_exact_revision_and_supersedes(world) -> None:
    created = create_term(world, world.glossary_a, status="published")
    term_id = created.json()["id"]
    first = save_draft(term_id, created.headers["ETag"], definition="v2")
    second = save_draft(term_id, first.headers["ETag"], definition="v3")
    stale_id = first.json()["working_revision_id"]
    current_id = second.json()["working_revision_id"]
    assert stale_id != current_id

    stale = client.post(
        f"/business-terms/{term_id}/working/publish",
        json={"revision_id": stale_id},
        headers={"If-Match": second.headers["ETag"]},
    )
    assert stale.status_code == 409

    published = client.post(
        f"/business-terms/{term_id}/working/publish",
        json={"revision_id": current_id},
        headers={"If-Match": second.headers["ETag"]},
    )
    assert published.status_code == 200
    assert published.json()["definition"] == "v3"
    assert published.json()["working_revision_id"] is None
    assert published.json()["version"] == 3

    history = client.get(f"/business-terms/{term_id}/revisions").json()
    assert [(r["revision_number"], r["state"]) for r in history] == [
        (3, "published"),
        (2, "superseded"),
        (1, "superseded"),
    ]
    lineage = {r["revision_number"]: r["parent_revision_id"] for r in history}
    assert lineage[1] is None
    assert lineage[2] == history[2]["id"]
    assert lineage[3] == history[1]["id"]
    assert history[0]["published_by_id"] == world.owner.id


def test_properties_are_snapshotted_per_revision(world) -> None:
    created = create_term(
        world,
        world.glossary_a,
        status="published",
        properties=[{"name": "Steward", "value": "Ann"}],
    )
    term_id = created.json()["id"]
    first_id = created.json()["published_revision_id"]
    draft = save_draft(
        term_id,
        created.headers["ETag"],
        properties=[
            {"name": "Steward", "value": "Bob"},
            {"name": "Alias", "value": "Client"},
            {"name": "Alias", "value": "Account holder"},
        ],
    )
    published = client.post(
        f"/business-terms/{term_id}/working/publish",
        json={"revision_id": draft.json()["working_revision_id"]},
        headers={"If-Match": draft.headers["ETag"]},
    )
    assert published.status_code == 200

    old = client.get(f"/business-terms/{term_id}/revisions/{first_id}").json()
    assert old["properties"] == [{"name": "Steward", "value": "Ann"}]
    new = client.get(f"/business-terms/{term_id}/published").json()
    assert [(p["name"], p["value"]) for p in new["properties"]] == [
        ("Steward", "Bob"),
        ("Alias", "Client"),
        ("Alias", "Account holder"),
    ]


def test_rename_keeps_identity_and_history(world) -> None:
    created = create_term(world, world.glossary_a, name="Client", status="published")
    term_id = created.json()["id"]
    draft = save_draft(term_id, created.headers["ETag"], name="Customer")
    published = client.post(
        f"/business-terms/{term_id}/working/publish",
        json={"revision_id": draft.json()["working_revision_id"]},
        headers={"If-Match": draft.headers["ETag"]},
    )
    assert published.json()["id"] == term_id
    assert published.json()["name"] == "Customer"
    names = [
        r["name"] for r in client.get(f"/business-terms/{term_id}/revisions").json()
    ]
    assert names == ["Customer", "Client"]


def test_same_name_terms_in_different_glossaries_are_independent(world) -> None:
    a = create_term(world, world.glossary_a, status="published").json()
    b = create_term(world, world.glossary_b, status="published").json()
    assert a["id"] != b["id"]
    # Creation may publish immediately, so use its returned concurrency generation.
    draft = save_draft(a["id"], f'"{a["row_version"]}"', definition="only A changes")
    published = client.post(
        f"/business-terms/{a['id']}/working/publish",
        json={"revision_id": draft.json()["working_revision_id"]},
        headers={"If-Match": draft.headers["ETag"]},
    )
    assert published.json()["definition"] == "only A changes"
    other = client.get(f"/business-terms/{b['id']}").json()
    assert other["definition"] == "first" and other["version"] == 1
    # A revision of one term is not addressable through another.
    assert (
        client.get(
            f"/business-terms/{b['id']}/revisions/{a['published_revision_id']}"
        ).status_code
        == 404
    )


def test_concurrent_edits_are_detected(world) -> None:
    created = create_term(world, world.glossary_a, status="published")
    term_id, etag = created.json()["id"], created.headers["ETag"]

    def attempt(text_value: str) -> int:
        # Independent authors submit the same concurrency token through separate HTTP clients.
        local = TestClient(app)
        try:
            return local.put(
                f"/business-terms/{term_id}/working",
                json={"name": "Customer", "definition": text_value, "properties": []},
                headers={"If-Match": etag},
            ).status_code
        finally:
            local.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(attempt, ["writer one", "writer two"]))
    assert results == [200, 412]

    assert save_draft(term_id, etag).status_code == 412
    missing = client.put(
        f"/business-terms/{term_id}/working",
        json={"name": "Customer", "definition": "x", "properties": []},
    )
    assert missing.status_code == 428


def test_archive_keeps_history_and_blocks_edits(world, db) -> None:
    created = create_term(world, world.glossary_a, status="published")
    term_id = created.json()["id"]
    archived = client.post(
        f"/business-terms/{term_id}/archive",
        headers={"If-Match": created.headers["ETag"]},
    )
    assert archived.status_code == 200 and archived.json()["archived"] is True
    assert save_draft(term_id, archived.headers["ETag"]).status_code == 409
    assert client.delete(f"/business-terms/{term_id}").status_code == 405
    restored = client.post(
        f"/business-terms/{term_id}/restore",
        headers={"If-Match": archived.headers["ETag"]},
    )
    assert restored.json()["archived"] is False
    assert len(client.get(f"/business-terms/{term_id}/revisions").json()) == 1
    assert db.scalar(select(BusinessTermRevision.id)) is not None


def test_data_product_business_term_links_follow_term_revision_lifecycle(
    world, db
) -> None:
    domain_id = db.scalar(select(Domain.id))
    products = [
        DataProduct(
            name=name,
            definition="A test product.",
            type="subject-oriented",
            update_frequency="daily",
            data_product_owner_id=world.owner.id,
            domain_id=domain_id,
            certification_status=False,
        )
        for name in ("Customer 360", "Marketing Analytics")
    ]
    db.add_all(products)
    db.commit()

    term = create_term(world, world.glossary_a, status="published")
    term_id = term.json()["id"]
    first_product_id, second_product_id = (product.id for product in products)

    first_link = client.post(
        f"/data-products/{first_product_id}/business-terms",
        json={"business_term_id": term_id},
    )
    assert first_link.status_code == 201, first_link.text
    assert first_link.json()["state"] == "draft"
    assert first_link.json()["business_term_id"] == term_id
    assert first_link.json()["introduced_revision_id"] is None

    repeated = client.post(
        f"/data-products/{first_product_id}/business-terms",
        json={"business_term_id": term_id},
    )
    assert repeated.status_code == 200
    assert repeated.json()["id"] == first_link.json()["id"]
    assert (
        client.get(f"/data-products/{first_product_id}/business-terms").json()[0][
            "state"
        ]
        == "draft"
    )

    current = client.get(f"/business-terms/{term_id}")
    published = client.post(
        f"/business-terms/{term_id}/working/publish",
        json={"revision_id": current.json()["working_revision_id"]},
        headers={"If-Match": current.headers["ETag"]},
    )
    assert published.status_code == 200, published.text
    live_first_link = client.get(
        f"/data-products/{first_product_id}/business-terms"
    ).json()[0]
    assert live_first_link["state"] == "published"
    assert (
        live_first_link["introduced_revision_id"]
        == published.json()["published_revision_id"]
    )

    second_link = client.post(
        f"/data-products/{second_product_id}/business-terms",
        json={"business_term_id": term_id},
    )
    assert second_link.status_code == 201, second_link.text
    current = client.get(f"/business-terms/{term_id}")
    published = client.post(
        f"/business-terms/{term_id}/working/publish",
        json={"revision_id": current.json()["working_revision_id"]},
        headers={"If-Match": current.headers["ETag"]},
    )
    assert published.status_code == 200, published.text
    assert (
        len(
            db.scalars(
                select(DataProductBusinessTerm).where(
                    DataProductBusinessTerm.business_term_id == term_id,
                    DataProductBusinessTerm.state == "published",
                )
            ).all()
        )
        == 2
    )

    current_link = client.get(
        f"/data-products/{first_product_id}/business-terms"
    ).json()[0]
    removed = client.delete(
        f"/data-products/{first_product_id}/business-terms/{term_id}",
        headers={"If-Match": f'"{current_link["row_version"]}"'},
    )
    assert removed.status_code == 204
    pending = client.get(f"/data-products/{first_product_id}/business-terms").json()[0]
    assert pending["pending_retirement"] is True
    current = client.get(f"/business-terms/{term_id}")
    published = client.post(
        f"/business-terms/{term_id}/working/publish",
        json={"revision_id": current.json()["working_revision_id"]},
        headers={"If-Match": current.headers["ETag"]},
    )
    assert published.status_code == 200, published.text
    assert client.get(f"/data-products/{first_product_id}/business-terms").json() == []
    retired = client.get(
        f"/data-products/{first_product_id}/business-terms?include_retired=true"
    )
    assert retired.status_code == 200
    assert retired.json()[0]["state"] == "retired"
    assert (
        retired.json()[0]["retired_revision_id"]
        == published.json()["published_revision_id"]
    )
    assert (
        len(client.get(f"/data-products/{second_product_id}/business-terms").json())
        == 1
    )

    relinked = client.post(
        f"/data-products/{first_product_id}/business-terms",
        json={"business_term_id": term_id},
    )
    assert relinked.status_code == 201, relinked.text
    current = client.get(f"/business-terms/{term_id}")
    discarded = client.delete(
        f"/business-terms/{term_id}/working",
        headers={"If-Match": current.headers["ETag"]},
    )
    assert discarded.status_code == 200, discarded.text
    still_retired = client.get(
        f"/data-products/{first_product_id}/business-terms?include_retired=true"
    )
    assert still_retired.json()[0]["state"] == "retired"
    assert len(db.scalars(select(DataProductBusinessTerm)).all()) == 2


def test_legacy_put_is_removed_without_writing_revisions(world) -> None:
    created = create_term(world, world.glossary_a, status="published").json()
    body = {
        "glossary_id": world.glossary_a,
        "name": "Customer",
        "definition": "old direct write",
        "status": "draft",
        "business_term_owner_id": world.owner.id,
    }
    path = f"/business-terms/{created['id']}"
    # Compare read projections because the detail endpoint includes the computed overview.
    before = client.get(path).json()
    draft = client.put(path, json=body)
    assert draft.status_code == 405
    assert client.get(path).json() == before
    assert len(client.get(f"/business-terms/{created['id']}/revisions").json()) == 1


def test_non_owner_cannot_write_and_never_published_draft_discard(world) -> None:
    created = create_term(world, world.glossary_a)
    term_id = created.json()["id"]
    world.act_as(world.other)
    assert save_draft(term_id, created.headers["ETag"]).status_code == 403
    world.act_as(world.owner)
    discard = client.delete(
        f"/business-terms/{term_id}/working", headers={"If-Match": '"1"'}
    )
    assert discard.status_code == 409


def test_revision_content_is_immutable(world, db) -> None:
    create_term(world, world.glossary_a, status="published")
    revision = db.scalars(select(BusinessTermRevision)).one()
    revision.definition = "tampered"
    with pytest.raises(ValueError, match="immutable"):
        db.commit()
    db.rollback()
    revision = db.scalars(select(BusinessTermRevision)).one()
    db.delete(revision)
    with pytest.raises(ValueError, match="cannot be deleted"):
        db.commit()
    db.rollback()
