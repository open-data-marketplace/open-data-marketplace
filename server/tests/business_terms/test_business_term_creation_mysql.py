"""Draft and immediate publication contracts against isolated PostgreSQL."""

from collections.abc import Generator
from dataclasses import dataclass
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.business_terms import service
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.main import app
from app.users.domain_responsibility import (
    DomainResponsibilityRole,
    UserDomainResponsibility,
)
from app.users.model import User

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)


@dataclass
class CreationWorld:
    db: Session
    actor: User
    glossary: Glossary
    client: TestClient
    name: str

    def payload(self) -> dict[str, object]:
        # Give each scenario distinct content so rollback checks cannot match other tests.
        return {
            "name": self.name,
            "definition": self.name,
            "glossary_id": self.glossary.id,
            "business_term_owner_id": self.actor.id,
            "properties": [{"name": "Purpose", "value": "Creation regression"}],
        }


@pytest.fixture
def world() -> Generator[CreationWorld, None, None]:
    # Savepoints keep API commits and rejected publications inside disposable test data.
    with (
        engine.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ) as db,
    ):
        name = f"creation-{uuid4().hex}"
        actor = User(
            username=name, password="unused", email=f"{name}@example.test", role="admin"
        )
        db.add(actor)
        db.flush()
        domain = Domain(
            name=name, description="Creation tests", functional_owner_id=actor.id
        )
        db.add(domain)
        db.flush()
        glossary = Glossary(
            name=name, description="", domain_id=domain.id, glossary_owner_id=actor.id
        )
        db.add(glossary)
        db.commit()
        previous = app.dependency_overrides.copy()
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: actor
        try:
            yield CreationWorld(db, actor, glossary, TestClient(app), name)
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(previous)
            db.close()
            transaction.rollback()


@pytest.mark.parametrize("status", ["draft", "published"])
@pytest.mark.parametrize(
    "role", ["admin", "lead_data_steward", "data_domain_owner", "steward", "unassigned"]
)
def test_creation_status_respects_domain_authority(
    world: CreationWorld, role: str, status: str
) -> None:
    # A glossary owner without a domain assignment must not acquire publication authority.
    world.actor.role = "admin" if role == "admin" else "guest"
    if role in ("lead_data_steward", "data_domain_owner", "steward"):
        assignment: DomainResponsibilityRole = role
        world.db.add(
            UserDomainResponsibility(
                user_id=world.actor.id,
                domain_id=world.glossary.domain_id,
                role=assignment,
            )
        )
    world.db.commit()
    response = world.client.post(
        "/business-terms", json={**world.payload(), "status": status}
    )
    allowed = role != "unassigned" and (status == "draft" or role != "steward")
    assert response.status_code == (201 if allowed else 403), response.text
    if not allowed:
        # Rejected publication must leave neither an identity nor its first revision.
        assert (
            world.db.scalar(
                select(BusinessTerm.id).where(BusinessTerm.name == world.name)
            )
            is None
        )
        assert (
            world.db.scalar(
                select(BusinessTermRevision.id).where(
                    BusinessTermRevision.definition == world.name
                )
            )
            is None
        )
        return

    # The response and stored revision must agree on publication, attribution and content.
    body = response.json()
    assert body["status"] == status
    assert body["version"] == 1
    assert response.headers["ETag"] == f'"{body["row_version"]}"'
    published = status == "published"
    pointer = "published_revision_id" if published else "working_revision_id"
    other_pointer = "working_revision_id" if published else "published_revision_id"
    assert body[pointer] is not None
    assert body[other_pointer] is None
    revision = world.db.get(BusinessTermRevision, body[pointer])
    assert revision is not None
    assert revision.state == status
    assert revision.created_by_id == world.actor.id
    assert revision.published_by_id == (world.actor.id if published else None)
    assert (revision.published_at is not None) == published
    read = world.client.get(
        f"/business-terms/{body['id']}/{'published' if published else 'working'}"
    )
    assert read.status_code == 200, read.text
    assert read.json()["properties"] == world.payload()["properties"]


def test_creation_defaults_to_draft_and_can_publish_later(world: CreationWorld) -> None:
    # Omitting status preserves the existing authoring workflow and its concurrency token.
    created = world.client.post("/business-terms", json=world.payload())
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["status"] == "draft"
    assert body["published_revision_id"] is None
    published = world.client.post(
        f"/business-terms/{body['id']}/working/publish",
        json={"revision_id": body["working_revision_id"]},
        headers={"If-Match": created.headers["ETag"]},
    )
    assert published.status_code == 200, published.text
    assert published.json()["status"] == "published"
    assert published.json()["published_revision_id"] == body["working_revision_id"]


def test_deleting_a_term_parent_preserves_its_children(world: CreationWorld) -> None:
    # The database keeps children and clears their parent link independently of ORM loading.
    parent = BusinessTerm(
        glossary_id=world.glossary.id,
        business_term_owner_id=world.actor.id,
        name=f"{world.name}-parent",
        definition="Parent",
    )
    child = BusinessTerm(
        glossary_id=world.glossary.id,
        business_term_owner_id=world.actor.id,
        name=f"{world.name}-child",
        definition="Child",
        parent=parent,
    )
    world.db.add_all([parent, child])
    world.db.flush()
    parent_id = parent.id
    child_id = child.id

    world.db.execute(delete(BusinessTerm).where(BusinessTerm.id == parent_id))
    world.db.expire(child)

    surviving_child = world.db.get(BusinessTerm, child_id)
    assert surviving_child is not None
    assert surviving_child.parent_id is None


@pytest.mark.parametrize("prefix", ["", "/api"])
def test_unassigned_guest_can_read_and_find_draft_terms(
    world: CreationWorld, prefix: str
) -> None:
    # A draft's publication state must not hide it from ordinary readers of its glossary.
    created = world.client.post("/business-terms", json=world.payload())
    assert created.status_code == 201, created.text
    term_id = created.json()["id"]
    guest = User(
        username=f"guest-{world.name}", password="unused", email="", role="guest"
    )
    world.db.add(guest)
    world.db.commit()
    app.dependency_overrides[get_current_user] = lambda: guest

    detail = world.client.get(f"{prefix}/business-terms/{term_id}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["status"] == "draft"
    assert detail.json()["definition"] == world.name
    listing = world.client.get(f"{prefix}/business-terms", params={"q": world.name})
    assert listing.status_code == 200
    assert term_id in [term["id"] for term in listing.json()]
    for selected_status in (None, "draft"):
        # Both the default listing/search and explicit Draft filters must work through the real database.
        glossary_params = {"status": selected_status} if selected_status else {}
        glossary_terms = world.client.get(
            f"{prefix}/glossaries/{world.glossary.id}/terms", params=glossary_params
        )
        assert glossary_terms.status_code == 200, glossary_terms.text
        assert term_id in [term["id"] for term in glossary_terms.json()["items"]]
        search_params = {"q": world.name, "entity_type": "business_term"}
        if selected_status:
            search_params["statuses"] = selected_status
        results = world.client.get(f"{prefix}/search", params=search_params)
        assert results.status_code == 200, results.text
        assert term_id in [term["id"] for term in results.json()["results"]]
        assert results.json()["total"] == 1

    # Read access does not give this unrelated guest access to the maintenance workflow.
    assert (
        world.client.get(f"{prefix}/business-terms/{term_id}/working").status_code
        == 403
    )


@pytest.mark.parametrize("status", ["approved", "archived", ""])
def test_creation_rejects_unknown_status(world: CreationWorld, status: str) -> None:
    # The two supported creation states do not allow arbitrary lifecycle values.
    response = world.client.post(
        "/business-terms", json={**world.payload(), "status": status}
    )
    assert response.status_code == 422
    assert (
        world.db.scalar(select(BusinessTerm.id).where(BusinessTerm.name == world.name))
        is None
    )


def test_creation_rolls_back_rejected_publication(
    world: CreationWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Future exact-revision review rules must also reject immediate publication atomically.
    def reject_publication(*_args: object) -> None:
        raise HTTPException(status_code=409, detail="Revision is not approved")

    monkeypatch.setattr(service, "authorize_publication", reject_publication)
    response = world.client.post(
        "/business-terms", json={**world.payload(), "status": "published"}
    )
    assert response.status_code == 409, response.text
    assert (
        world.db.scalar(select(BusinessTerm.id).where(BusinessTerm.name == world.name))
        is None
    )
    assert (
        world.db.scalar(
            select(BusinessTermRevision.id).where(
                BusinessTermRevision.definition == world.name
            )
        )
        is None
    )
