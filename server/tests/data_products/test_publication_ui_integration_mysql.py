"""UI reads and adapters observe the same immutable publication transaction."""

import asyncio
from copy import deepcopy
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from fastmcp.tools import FunctionTool
from sqlalchemy import delete, select

from app.authorization.authentication import get_current_principal
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.data_products import detail_service
from app.data_products.model import DataProduct, DataProductAsset, DataProductRelease
from app.data_products.odps_validation import parse_declaration
from app.data_products.publication_schemas import PublishRequest
from app.external_applications.authentication import get_publication_principal
from app.main import app
from app.mcp import runtime
from tests.data_products.test_product_publications_mysql import (
    catalog,
    programmatic_catalog,
)
from tests.data_products.test_product_publications_mysql import pytestmark as pytestmark
from tests.data_products.test_product_publications_mysql import world as world


@pytest.mark.parametrize("lifecycle", ["contained", "retired"])
def test_rest_revision_and_lifecycle_retain_exact_yaml(world, lifecycle):
    # Ordinary saves publish atomically; lifecycle actions preserve both immutable versions.
    product, _table, _column, _doc = catalog(world)
    app.dependency_overrides[get_db] = lambda: world.db
    app.dependency_overrides[get_current_user] = lambda: world.requester
    app.dependency_overrides[get_current_principal] = lambda: world.requester
    app.dependency_overrides[get_publication_principal] = lambda: world.requester
    try:
        with TestClient(app) as client:
            path = f"/data-products/{product.id}"
            assert client.get(f"{path}/release-summaries").json()["total"] == 0
            assert (
                client.get(f"{path}/publication-detail").json()["current_release"]
                is None
            )
            response = client.put(
                f"{path}/ui-updates",
                headers={"If-Match": f'"{product.last_updated.isoformat()}"'},
                json={"status": "published", "definition": "Initial purpose"},
            )
            assert response.status_code == 200, response.text
            assert response.json()["current_published_version"] == "1.0.0"
            original = client.get(f"{path}/releases/1.0.0/yaml").json()
            assert original["generated"] and original["read_only"]
            assert parse_declaration(original["yaml_text"])["description"] == {
                "purpose": "Initial purpose"
            }
            revised = client.put(
                f"{path}/ui-updates",
                headers={"If-Match": f'"{product.last_updated.isoformat()}"'},
                json={"definition": "Clarified purpose"},
            )
            assert revised.status_code == 200, revised.text
            assert revised.json()["current_published_version"] == "1.0.1"
            advanced = client.put(
                f"{path}/ui-updates",
                headers={"If-Match": f'"{product.last_updated.isoformat()}"'},
                json={"status": lifecycle},
            )
            assert advanced.status_code == 200, advanced.text
            current = client.get(f"{path}/releases/1.0.1/yaml").json()
            assert current["is_current"] and current["read_only"]
            for target in ["ideation", "design", "build"]:
                rejected = client.put(
                    f"{path}/ui-updates",
                    headers={"If-Match": f'"{product.last_updated.isoformat()}"'},
                    json={"status": target},
                )
                assert rejected.status_code == 409
                assert rejected.json()["detail"]["code"] == "PRODUCT_STATUS_TRANSITION"
            assert (
                client.get(f"{path}/releases/1.0.0/yaml").json()["yaml_text"]
                == original["yaml_text"]
            )
            assert client.get(f"{path}/releases/1.0.1/yaml").json() == current
            assert client.get(f"{path}/release-summaries").json()["total"] == 2
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_current_principal, None)
        app.dependency_overrides.pop(get_publication_principal, None)


def test_rejected_first_rest_publication_rolls_back_metadata_and_release(world):
    # Invalid output selection leaves no partial release or persisted form changes.
    product, table, _column, _doc = catalog(world)
    before = product.definition
    table.status = "archived"
    world.db.commit()
    app.dependency_overrides[get_db] = lambda: world.db
    app.dependency_overrides[get_current_user] = lambda: world.requester
    app.dependency_overrides[get_current_principal] = lambda: world.requester
    app.dependency_overrides[get_publication_principal] = lambda: world.requester
    try:
        with TestClient(app) as client:
            response = client.put(
                f"/data-products/{product.id}/ui-updates",
                headers={"If-Match": f'"{product.last_updated.isoformat()}"'},
                json={"status": "published", "definition": "Unsaved proposal"},
            )
            assert response.status_code == 422, response.text
            assert response.json()["detail"]["issues"]
            world.db.refresh(product)
            assert (
                product.status == "ideation"
                and product.current_published_version is None
            )
            assert product.definition == before
            assert (
                world.db.scalar(
                    select(DataProductRelease.id).where(
                        DataProductRelease.data_product_id == product.id
                    )
                )
                is None
            )
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_current_principal, None)
        app.dependency_overrides.pop(get_publication_principal, None)


def test_registered_mcp_default_uses_validated_publication_service(world, monkeypatch):
    # Isolate authentication only; run the registered adapter and real publication transaction.
    product, _table, _column, doc = programmatic_catalog(world)
    world.db.execute(
        delete(DataProductAsset).where(DataProductAsset.data_product_id == product.id)
    )
    world.db.flush()
    declaration = deepcopy(doc)
    declaration["id"] = str(uuid4())
    declaration["team"]["members"][0]["username"] = world.requester.username

    async def authenticated(_name, _request, operation):
        # Supply the fixture's authorized publisher without replacing domain validation.
        return operation(world.db, world.requester)

    monkeypatch.setattr(runtime, "_execute", authenticated)
    tool = asyncio.run(runtime.mcp.get_tools())["data_product_publish"]
    assert isinstance(tool, FunctionTool)
    result = asyncio.run(
        tool.fn(input=PublishRequest(declaration=declaration, confirmed=True))
    )
    saved = world.db.get(DataProduct, result.data_product_id)
    assert saved.status == "published" and saved.current_published_version == "1.0.0"
    assert result.channel == "mcp" and result.validation_report["valid"]
    stored = detail_service.release_yaml(saved.id, "1.0.0", world.db, world.requester)
    assert stored.yaml_text is not None
    assert parse_declaration(stored.yaml_text) == result.declaration
