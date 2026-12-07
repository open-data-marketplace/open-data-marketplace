"""Exercise worker-side taxonomy transactions using rollback-isolated PostgreSQL rows."""

from collections.abc import Generator
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.business_terms.models.term import BusinessTerm
from app.core.database import model_registry  # noqa: F401
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.relationships import service as relationship_service
from app.taxonomy.router import router
from app.users.model import User

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)
TAXONOMY = b"""
@prefix ex: <https://example.test/> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
ex:Parent a owl:Class ; rdfs:label "Parent" .
ex:Child a owl:Class ; rdfs:label "Child" ; rdfs:subClassOf ex:Parent .
"""


@pytest.fixture
def import_context() -> Generator[tuple[Session, TestClient, int], None, None]:
    # An outer transaction restores all fixture and import rows without resetting the database.
    with (
        engine.connect() as connection,
        connection.begin(),
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ) as db,
    ):
        owner = User(
            username=f"taxonomy-route-{uuid4().hex}",
            password="unused",
            email="",
            role="admin",
        )
        db.add(owner)
        db.flush()
        domain = Domain(
            name="Taxonomy route test", description="", functional_owner_id=owner.id
        )
        db.add(domain)
        db.flush()
        glossary = Glossary(
            name="Import target",
            description="",
            domain_id=domain.id,
            glossary_owner_id=owner.id,
        )
        db.add(glossary)
        db.commit()
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: owner
        yield db, TestClient(app), glossary.id


def test_preview_and_import_preserve_transaction_behavior(import_context) -> None:
    # The synchronous routes still preview the signed plan and atomically persist its terms.
    db, client, glossary_id = import_context
    path = f"/glossaries/{glossary_id}/taxonomy-import"
    files = {"file": ("terms.ttl", TAXONOMY, "text/turtle")}
    preview = client.post(f"{path}/validate", files=files)
    assert preview.status_code == 200, preview.text
    assert preview.json()["success"] is True
    assert preview.json()["new_terms"] == 2
    imported = client.post(
        path, files=files, data={"preview_token": preview.json()["preview_token"]}
    )
    assert imported.status_code == 200, imported.text
    assert imported.json()["terms_created"] == 2
    assert imported.json()["relationships_created"] == 1
    terms = list(
        db.scalars(select(BusinessTerm).where(BusinessTerm.glossary_id == glossary_id))
    )
    assert {term.name for term in terms} == {"Parent", "Child"}
    assert all(term.status == "draft" for term in terms)


def test_import_failure_rolls_back_terms(
    import_context, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A failure after term creation must still undo the complete import in the worker.
    db, client, glossary_id = import_context
    path = f"/glossaries/{glossary_id}/taxonomy-import"
    files = {"file": ("terms.ttl", TAXONOMY, "text/turtle")}
    preview = client.post(f"{path}/validate", files=files)
    assert preview.status_code == 200, preview.text
    failure = Mock(side_effect=HTTPException(409, "Relationship rejected"))
    monkeypatch.setattr(relationship_service, "create_relationship", failure)
    response = client.post(
        path, files=files, data={"preview_token": preview.json()["preview_token"]}
    )
    assert response.status_code == 409, response.text
    assert response.json()["error_code"] == "import_failed"
    failure.assert_called_once()
    assert (
        db.scalar(
            select(BusinessTerm.id).where(BusinessTerm.glossary_id == glossary_id)
        )
        is None
    )
    assert db.get(Glossary, glossary_id) is not None
