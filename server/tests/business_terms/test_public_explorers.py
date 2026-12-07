"""Anonymous exploration shares recorded evidence without granting contribution authority."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.business_terms.models.revision import BusinessTermRevision
from app.core.database.session import get_db
from app.glossaries.model import Glossary
from app.main import app
from tests.business_terms import test_business_explorer_mysql as explorer_tests
from tests.data_use_contracts import test_data_use_contracts_mysql as persistence

world = persistence.world
mapped = explorer_tests.mapped
pytestmark = persistence.pytestmark


@pytest.fixture
def public_explorer(mapped, monkeypatch):
    # Publish the semantic fixtures through immutable snapshots in an isolated test catalogue.
    world, obj, attr, *_ = mapped
    for term in (obj, attr):
        revision = BusinessTermRevision(
            business_term_id=term.id,
            revision_number=1,
            _name=term.name,
            _definition=term.definition,
            kind=term.kind,
            state="published",
            created_by_id=world.requester.id,
            published_by_id=world.requester.id,
            published_at=datetime.now(UTC),
        )
        world.db.add(revision)
        world.db.flush()
        term.published_revision_id = revision.id
        term.status = "published"
    world.db.flush()
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "public")
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: world.db
    try:
        yield TestClient(app), mapped
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


@pytest.mark.parametrize("prefix", ["/public", "/api/public"])
def test_public_explorer_starting_subjects_and_context(public_explorer, prefix):
    # Every starting kind serves the shared graph, with published Products and intact edge endpoints.
    client, mapped = public_explorer
    world, obj, attr, model, entity, attribute, table, _, product, successor = mapped
    paths = [
        f"business-terms/{obj.id}/explorer",
        f"business-terms/{attr.id}/explorer?view=cross_domain",
        f"data-products/{product.id}/explorer",
        f"assets/{table.id}/explorer",
        f"logical-data-models/{model.id}/explorer?entity_id={entity.id}",
        f"logical-data-models/{model.id}/explorer?attribute_id={attribute.id}",
        f"use-cases/{world.case.id}/explorer",
    ]
    for path in paths:
        response = client.get(f"{prefix}/{path}")
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        graph = response.json()
        nodes = {node["id"] for node in graph["nodes"]}
        assert graph["root_id"] in nodes
        assert f"product:{successor.id}" not in nodes
        assert all(
            edge["source"] in nodes and edge["target"] in nodes
            for edge in graph["edges"]
        )
    response = client.get(f"{prefix}/logical-data-models/{model.id}/entities?limit=1")
    assert response.status_code == 200, response.text
    assert response.json()["items"][0]["id"] == entity.id
    response = client.get(
        f"{prefix}/logical-data-models/{model.id}/attributes?entity_id={entity.id}&limit=1"
    )
    assert response.status_code == 200, response.text
    assert response.json()["selected_entity"]["id"] == entity.id


def test_public_explorers_keep_hidden_roots_and_private_terms_opaque(public_explorer):
    # Metadata visibility applies to root reads and reverse semantic traversal alike.
    client, mapped = public_explorer
    world, obj, _, model, entity, _, table, _, _, successor = mapped
    assert (
        client.get(f"/api/public/data-products/{successor.id}/explorer").status_code
        == 404
    )
    glossary = world.db.get(Glossary, obj.glossary_id)
    assert glossary is not None
    glossary.status = "private"
    world.db.flush()
    assert (
        client.get(f"/api/public/business-terms/{obj.id}/explorer").status_code == 404
    )
    graph = client.get(f"/api/public/assets/{table.id}/explorer").json()
    assert graph["counts"]["business"] == 0
    entity.status = "draft"
    world.db.flush()
    assert (
        client.get(
            f"/api/public/logical-data-models/{model.id}/explorer?entity_id={entity.id}"
        ).status_code
        == 404
    )
    assert client.get("/api/public/assets/999999/explorer").status_code == 404


def test_public_explorers_validate_selection_and_respect_private_mode(
    public_explorer, monkeypatch
):
    # Public graph reads cannot bypass the deployment gate, write authentication, or concept selection rules.
    client, mapped = public_explorer
    _, obj, _, model, entity, attribute, table, _, product, _ = mapped
    base = f"/api/public/logical-data-models/{model.id}/explorer"
    assert client.get(base).status_code == 422
    assert (
        client.get(
            f"{base}?entity_id={entity.id}&attribute_id={attribute.id}"
        ).status_code
        == 422
    )
    assert client.get(f"{base}?entity_id=0").status_code == 422
    assert (
        client.post(
            f"/api/collections/{obj.glossary_id}/ai-mapping-analyses", json={}
        ).status_code
        == 401
    )
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "private")
    for path in [
        f"business-terms/{obj.id}",
        f"data-products/{product.id}",
        f"assets/{table.id}",
        f"logical-data-models/{model.id}",
    ]:
        assert client.get(f"/api/public/{path}/explorer").status_code == 401
