"""Verify country reconciliation and existing domain contracts on isolated PostgreSQL."""

from collections.abc import Iterator

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.main import app
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from scripts.ensure_international_country_domains import COUNTRIES, reconcile

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL _test database",
)


@pytest.fixture
def catalogue(mysql_catalogue) -> Iterator[tuple[Session, Domain, User]]:
    # API commits stay inside a fixture-owned transaction, never the developer's catalogue.
    with (
        engine.connect() as connection,
        connection.begin(),
        Session(bind=connection, join_transaction_mode="create_savepoint") as db,
    ):
        owner = User(
            username="country-owner", password="unused", email="", role="admin"
        )
        db.add(owner)
        db.flush()
        international = Domain(
            name="International",
            description="Existing international business scope",
            functional_owner_id=owner.id,
            icon="globe-2",
        )
        db.add(international)
        db.flush()
        yield db, international, owner


def test_reconcile_creates_exact_children_and_is_repeatable(catalogue) -> None:
    # New countries have explicit ownership; a repeated run changes no identities or timestamps.
    db, international, owner = catalogue
    before = (international.id, international.description, international.updated_at)
    assert reconcile(db)["created"] == list(COUNTRIES)
    assert not db.new
    assert db.scalar(select(func.count()).select_from(Domain)) == 1

    assert reconcile(db, apply=True)["created"] == list(COUNTRIES)
    children = list(
        db.scalars(select(Domain).where(Domain.parent_domain_id == international.id))
    )
    assert {child.name for child in children} == set(COUNTRIES)
    assert len(children) == 8
    assert all(child.functional_owner_id == owner.id for child in children)
    assignments = list(db.scalars(select(UserDomainResponsibility)))
    assert {(item.domain_id, item.user_id, item.role) for item in assignments} == {
        (child.id, owner.id, "data_domain_owner") for child in children
    }
    snapshot = [(child.id, child.updated_at) for child in children]
    assert reconcile(db, apply=True) == {
        "created": [],
        "reparented": [],
        "unchanged": list(COUNTRIES),
    }
    assert [(child.id, child.updated_at) for child in children] == snapshot
    assert (
        international.id,
        international.description,
        international.updated_at,
    ) == before
    assert db.scalar(select(func.count()).select_from(Domain)) == 9


def test_reconcile_reuses_country_and_preserves_its_content(catalogue) -> None:
    # Reparenting must not replace a country's owner, responsibilities or retained descendants.
    db, international, owner = catalogue
    country_owner = User(
        username="belgium-owner", password="unused", email="", role="guest"
    )
    db.add(country_owner)
    db.flush()
    belgium = Domain(
        name=" Belgium ",
        description="Retained local scope",
        functional_owner_id=country_owner.id,
        icon="shield",
    )
    db.add(belgium)
    db.flush()
    glossary = Glossary(
        name="Local terms",
        description="Retained glossary",
        domain_id=belgium.id,
        glossary_owner_id=country_owner.id,
    )
    descendant = Domain(
        name="Local reporting",
        description="",
        functional_owner_id=owner.id,
        parent_domain_id=belgium.id,
    )
    responsibility = UserDomainResponsibility(
        user_id=country_owner.id, domain_id=belgium.id, role="data_domain_owner"
    )
    db.add_all([glossary, descendant, responsibility])
    db.flush()
    identity = (belgium.id, glossary.id, responsibility.id)

    changes = reconcile(db, apply=True)

    assert changes["reparented"] == ["Belgium"]
    assert len(changes["created"]) == 7
    assert (belgium.id, glossary.id, responsibility.id) == identity
    assert belgium.parent_domain_id == international.id
    assert belgium.functional_owner_id == country_owner.id
    assert (belgium.name, belgium.description, belgium.icon) == (
        " Belgium ",
        "Retained local scope",
        "shield",
    )
    assert glossary.domain_id == belgium.id
    assert descendant.parent_domain_id == belgium.id


@pytest.mark.parametrize("name", ["international", "Belgium"])
def test_reconcile_rejects_ambiguous_names_without_changes(
    catalogue, name: str
) -> None:
    # The schema permits duplicate names, so maintenance must never pick an arbitrary match.
    db, _international, owner = catalogue
    copies = 1 if name == "international" else 2
    db.add_all(
        Domain(name=name, description="", functional_owner_id=owner.id)
        for _ in range(copies)
    )
    db.flush()
    with pytest.raises(ValueError, match="found 2"):
        reconcile(db, apply=True)
    assert not db.new
    assert not db.dirty


def test_reconcile_requires_existing_international(catalogue) -> None:
    # An absent International is not an invitation to manufacture a replacement domain.
    db, international, _owner = catalogue
    international.name = "Another domain"
    db.flush()
    with pytest.raises(ValueError, match="International domain; found 0"):
        reconcile(db, apply=True)
    assert db.scalar(select(func.count()).select_from(Domain)) == 1


def test_reconcile_preserves_unexpected_children(catalogue) -> None:
    # Exact-country reconciliation cannot silently delete or detach another business domain.
    db, international, owner = catalogue
    other = Domain(
        name="Regional reporting",
        description="",
        functional_owner_id=owner.id,
        parent_domain_id=international.id,
    )
    db.add(other)
    db.flush()
    with pytest.raises(ValueError, match="unexpected children: Regional reporting"):
        reconcile(db, apply=True)
    assert other.parent_domain_id == international.id
    assert not db.new
    assert not db.dirty


def test_reconcile_respects_existing_branch_depth(catalogue) -> None:
    # A proposed country move must retain the existing three-level hierarchy guarantee.
    db, international, owner = catalogue
    belgium = Domain(name="Belgium", description="", functional_owner_id=owner.id)
    db.add(belgium)
    db.flush()
    child = Domain(
        name="Regional reporting",
        description="",
        functional_owner_id=owner.id,
        parent_domain_id=belgium.id,
    )
    db.add(child)
    db.flush()
    db.add(
        Domain(
            name="Local reporting",
            description="",
            functional_owner_id=owner.id,
            parent_domain_id=child.id,
        )
    )
    db.flush()
    with pytest.raises(HTTPException, match="cannot exceed 3 levels"):
        reconcile(db, apply=True)
    assert belgium.parent_domain_id is None
    assert international.parent_domain_id is None
    assert not db.new
    assert not db.dirty


def test_existing_domain_apis_expose_country_relationships(catalogue) -> None:
    # The existing list and detail schemas already carry each country's real parent identity.
    db, international, owner = catalogue
    reconcile(db, apply=True)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: owner
    try:
        with TestClient(app) as client:
            response = client.get("/domains")
            assert response.status_code == 200
            records = response.json()
            children = [
                item for item in records if item["parent_domain_id"] == international.id
            ]
            assert {item["name"] for item in children} == set(COUNTRIES)
            assert len(children) == 8
            assert sum(item["name"] == "International" for item in records) == 1
            belgium = next(item for item in children if item["name"] == "Belgium")
            detail = client.get(f"/domains/{belgium['id']}")
            assert detail.status_code == 200
            assert detail.json()["parent_domain_id"] == international.id
    finally:
        app.dependency_overrides.clear()
