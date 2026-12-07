"""Use Case term links on MySQL, including authorization and endpoint visibility."""

from collections.abc import Generator
from dataclasses import dataclass
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.business_terms.models.term import BusinessTerm
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.main import app
from app.use_cases.model import UseCase, UseCaseBusinessTerm
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)


@dataclass
class World:
    db: Session
    editor: User
    other: User
    terms: list[BusinessTerm]
    case: UseCase
    client: TestClient


@pytest.fixture
def world() -> Generator[World, None, None]:
    with (
        engine.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ) as db,
    ):
        prefix = uuid4().hex
        editor = User(
            username=prefix,
            password="not-a-login",
            email=f"{prefix}@example.test",
            role="guest",
        )
        other = User(
            username=f"{prefix}-other",
            password="not-a-login",
            email="other@example.test",
        )
        db.add_all([editor, other])
        db.flush()
        domain = Domain(
            name=prefix, description="Test domain", functional_owner_id=editor.id
        )
        db.add(domain)
        db.flush()
        public = Glossary(
            name=prefix,
            description="",
            domain_id=domain.id,
            glossary_owner_id=editor.id,
        )
        private = Glossary(
            name=f"{prefix}-private",
            description="",
            domain_id=domain.id,
            glossary_owner_id=other.id,
            status="private",
        )
        db.add_all([public, private])
        db.flush()
        terms = [
            BusinessTerm(
                name=f"Term {i}",
                definition=f"Definition {i}",
                glossary_id=private.id if i == 2 else public.id,
                business_term_owner_id=other.id,
                archived=i == 3,
            )
            for i in range(4)
        ]
        case = UseCase(
            name=prefix,
            description="Original description",
            business_objective="Support decisions",
            type="offensive",
            status="active",
            domain_id=domain.id,
            use_case_owner_id=editor.id,
        )
        db.add_all([*terms, case])
        db.commit()
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: editor
        try:
            yield World(db, editor, other, terms, case, TestClient(app))
        finally:
            app.dependency_overrides.pop(get_db, None)
            app.dependency_overrides.pop(get_current_user, None)
            db.close()
            transaction.rollback()


def payload(world: World) -> dict[str, object]:
    case = world.case
    return {
        "name": case.name,
        "description": case.description,
        "business_objective": case.business_objective,
        "type": case.type,
        "status": case.status,
        "domain_id": case.domain_id,
        "use_case_owner_id": world.editor.id,
    }


def test_existing_write_endpoints_create_and_replace_links_with_omission_preserved(
    world: World,
) -> None:
    body = {
        **payload(world),
        "business_term_ids": [world.terms[0].id, world.terms[1].id],
    }
    response = world.client.post("/use-cases", json=body)
    assert response.status_code == 201, response.text
    identifier = response.json()["id"]
    path = f"/use-cases/{identifier}"
    response = world.client.get(path)
    assert {t["id"] for t in response.json()["business_terms"]} == {
        t.id for t in world.terms[:2]
    }
    assert world.client.put(path, json=body).status_code == 200
    assert world.client.put(path, json=payload(world)).status_code == 200
    assert len(world.client.get(path).json()["business_terms"]) == 2
    assert (
        world.client.put(
            path, json={**body, "business_term_ids": [world.terms[0].id]}
        ).status_code
        == 200
    )
    assert len(world.client.get(path).json()["business_terms"]) == 1
    assert (
        world.client.put(path, json={**body, "business_term_ids": []}).status_code
        == 200
    )
    assert world.client.get(path).json()["business_terms"] == []


@pytest.mark.parametrize("term_index", [3, None])
def test_archived_and_missing_term_ids_are_rejected_atomically(
    world: World, term_index: int | None
) -> None:
    identifier = world.terms[term_index].id if term_index is not None else 2147483647
    original = world.case.description
    response = world.client.put(
        f"/use-cases/{world.case.id}",
        json={
            **payload(world),
            "description": "Must not persist",
            "business_term_ids": [world.terms[0].id, identifier],
        },
    )
    assert response.status_code == 422, response.text
    world.db.rollback()
    world.db.refresh(world.case)
    assert world.case.description == original
    assert not list(
        world.db.scalars(
            select(UseCaseBusinessTerm).where(
                UseCaseBusinessTerm.use_case_id == world.case.id
            )
        )
    )


def test_maintainer_can_link_a_private_labelled_term(world: World) -> None:
    # A use-case owner also needs explicit exact-domain governance to read a private target.
    world.db.add(
        UserDomainResponsibility(
            user_id=world.editor.id, domain_id=world.case.domain_id, role="steward"
        )
    )
    world.db.commit()
    response = world.client.put(
        f"/use-cases/{world.case.id}",
        json={
            **payload(world),
            "business_term_ids": [world.terms[0].id, world.terms[2].id],
        },
    )
    assert response.status_code == 200, response.text
    detail = world.client.get(f"/use-cases/{world.case.id}").json()
    assert {term["id"] for term in detail["business_terms"]} == {
        world.terms[0].id,
        world.terms[2].id,
    }


def test_detail_filters_private_terms_by_glossary_access_and_omits_archived_terms(
    world: World,
) -> None:
    world.db.add_all(
        UseCaseBusinessTerm(use_case_id=world.case.id, business_term_id=term.id)
        for term in world.terms
    )
    world.db.commit()
    response = world.client.get(f"/use-cases/{world.case.id}")
    assert response.status_code == 200, response.text
    assert {term["id"] for term in response.json()["business_terms"]} == {
        term.id for term in world.terms[:2]
    }
    # A separate reader has neither domain authority nor ownership of this Use Case.
    app.dependency_overrides[get_current_user] = lambda: world.other
    # The private glossary owner can read its linked terms without acquiring Use Case maintenance.
    detail = world.client.get(f"/use-cases/{world.case.id}").json()
    assert world.terms[2].id in {term["id"] for term in detail["business_terms"]}
    response = world.client.put(
        f"/use-cases/{world.case.id}",
        json={**payload(world), "business_term_ids": []},
    )
    assert response.status_code == 403


def test_pair_unique_constraint_foreign_keys_and_use_case_cascade(world: World) -> None:
    link = UseCaseBusinessTerm(
        use_case_id=world.case.id, business_term_id=world.terms[0].id
    )
    world.db.add(link)
    world.db.commit()
    link_id = link.id
    with pytest.raises(IntegrityError), world.db.begin_nested():
        world.db.add(
            UseCaseBusinessTerm(
                use_case_id=world.case.id, business_term_id=world.terms[0].id
            )
        )
        world.db.flush()
    with pytest.raises(IntegrityError), world.db.begin_nested():
        world.db.delete(world.terms[0])
        world.db.flush()
    with pytest.raises(IntegrityError), world.db.begin_nested():
        world.db.add(
            UseCaseBusinessTerm(
                use_case_id=2147483647, business_term_id=world.terms[0].id
            )
        )
        world.db.flush()
    with pytest.raises(IntegrityError), world.db.begin_nested():
        world.db.add(
            UseCaseBusinessTerm(use_case_id=world.case.id, business_term_id=2147483647)
        )
        world.db.flush()
    world.db.delete(world.case)
    world.db.commit()
    world.db.expire_all()
    assert world.db.get(UseCaseBusinessTerm, link_id) is None
    assert world.db.get(BusinessTerm, world.terms[0].id) is not None
