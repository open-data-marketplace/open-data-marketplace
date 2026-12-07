"""Product meaning stays in its Glossary domain throughout the revision lifecycle."""

from dataclasses import dataclass
from typing import Literal
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.business_terms import service as term_service
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import BusinessTermCreate
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.data_products import service
from app.data_products.model import DataProduct, DataProductBusinessTerm
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.main import app
from app.users.model import User

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL _test database",
)


@dataclass
class World:
    db: Session
    admin: User
    reader: User
    product: DataProduct
    own: list[BusinessTerm]
    foreign: BusinessTerm
    other_domain: Domain


@pytest.fixture
def world(mysql_catalogue):
    # Create only this module's governance records; never reset the application catalogue.
    isolated, _ = mysql_catalogue
    with Session(isolated, expire_on_commit=False) as db:
        admin = User(
            username=uuid4().hex, password="unused", role="admin", email=uuid4().hex
        )
        reader = User(
            username=uuid4().hex, password="unused", role="guest", email=uuid4().hex
        )
        db.add_all([admin, reader])
        db.flush()
        domains = [
            Domain(
                name=uuid4().hex,
                description="Test domain",
                functional_owner_id=admin.id,
            )
            for _ in range(2)
        ]
        db.add_all(domains)
        db.flush()
        glossaries = [
            Glossary(
                name=uuid4().hex,
                description="Test glossary",
                domain_id=domain.id,
                glossary_owner_id=admin.id,
                status="public",
            )
            for domain in domains
        ]
        private = Glossary(
            name=uuid4().hex,
            description="Private meaning",
            domain_id=domains[0].id,
            glossary_owner_id=admin.id,
            status="private",
        )
        product = DataProduct(
            name=uuid4().hex,
            definition="Test Product",
            type="subject-oriented",
            update_frequency="daily",
            data_product_owner_id=admin.id,
            domain_id=domains[0].id,
            certification_status=False,
        )
        db.add_all([*glossaries, private, product])
        db.commit()

        def term(
            glossary: Glossary,
            *,
            status: Literal["draft", "published"] = "published",
            archived: bool = False,
        ):
            # Use real publication so picker eligibility and relationship history are authentic.
            result = term_service.create_term(
                db,
                BusinessTermCreate(
                    name=uuid4().hex,
                    definition="Test definition",
                    glossary_id=glossary.id,
                    business_term_owner_id=admin.id,
                    status=status,
                ),
                admin,
            )
            if archived:
                result.archived = True
                db.commit()
            return result

        own = [term(glossaries[0]) for _ in range(2)]
        foreign = term(glossaries[1])
        term(glossaries[0], status="draft")
        term(glossaries[0], archived=True)
        term(private)
        yield World(db, admin, reader, product, own, foreign, domains[1])


def test_picker_and_http_mutations_use_saved_product_domain(world):
    # Query overrides cannot broaden discovery; direct writes cannot bypass the selector.
    db, product = world.db, world.product
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: world.reader
    try:
        client = TestClient(app)
        pages = [
            client.get(
                f"/data-products/{product.id}/available-business-terms",
                params={
                    "offset": offset,
                    "limit": 1,
                    "domain_id": world.other_domain.id,
                },
            )
            for offset in range(3)
        ]
        assert all(response.status_code == 200 for response in pages)
        assert [item["id"] for response in pages for item in response.json()] == [
            term.id for term in world.own
        ]
        assert (
            client.get(
                f"/data-products/{product.id}/available-business-terms?limit=101"
            ).status_code
            == 422
        )
        app.dependency_overrides[get_current_user] = lambda: world.admin
        response = client.post(
            f"/data-products/{product.id}/business-terms",
            json={"business_term_id": world.foreign.id},
        )
        assert response.status_code == 422
        db.rollback()
        assert (
            db.scalar(
                select(DataProductBusinessTerm).where(
                    DataProductBusinessTerm.data_product_id == product.id
                )
            )
            is None
        )
    finally:
        app.dependency_overrides.clear()


def test_publication_rechecks_domain_after_proposal(world):
    # A valid proposal cannot become effective after its Product changes domain.
    db, term = world.db, world.own[0]
    service.link_business_term(world.product.id, term.id, db, world.admin)
    revision_id, published_id = term.working_revision_id, term.published_revision_id
    world.product.domain_id = world.other_domain.id
    db.commit()
    for operation in (
        lambda: service.link_business_term(world.product.id, term.id, db, world.admin),
        lambda: term_service.publish_working_revision(
            db, term.id, revision_id, world.admin, term.row_version
        ),
    ):
        with pytest.raises(HTTPException) as error:
            operation()
        assert error.value.status_code == 422
        db.rollback()
    assert term.published_revision_id == published_id
    assert term.working_revision_id == revision_id
    link = db.scalar(
        select(DataProductBusinessTerm).where(
            DataProductBusinessTerm.data_product_id == world.product.id
        )
    )
    assert link.state == "draft"


def test_valid_link_publishes_but_foreign_retirement_cannot_be_cancelled(world):
    # Existing links can be removed after a domain change; restoring them cannot retain a violation.
    db, term = world.db, world.own[0]
    service.link_business_term(world.product.id, term.id, db, world.admin)
    term_service.publish_working_revision(
        db, term.id, term.working_revision_id, world.admin, term.row_version
    )
    link = db.scalar(
        select(DataProductBusinessTerm).where(
            DataProductBusinessTerm.data_product_id == world.product.id
        )
    )
    assert link.state == "published"
    world.product.domain_id = world.other_domain.id
    db.commit()
    service.unlink_business_term(
        world.product.id, term.id, db, world.admin, link.row_version
    )
    with pytest.raises(HTTPException) as error:
        service.restore_business_term_link(
            world.product.id, term.id, db, world.admin, link.row_version
        )
    assert error.value.status_code == 422
    db.rollback()
    term_service.publish_working_revision(
        db, term.id, term.working_revision_id, world.admin, term.row_version
    )
    db.refresh(link)
    assert link.state == "retired"
