"""Use Case roots preserve explicit registrations and each exact Product's authorized asset scope."""

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import event

from app.assets.model import Asset
from app.business_terms.explorer import read_use_case_explorer
from app.core.database.session import get_db
from app.data_products.model import DataProduct, DataProductAsset, DataProductUseCase
from app.glossaries.model import Glossary
from app.main import app
from app.use_cases.model import UseCase
from tests.business_terms import test_business_explorer_mysql as explorer_tests
from tests.data_use_contracts import test_data_use_contracts_mysql as persistence

mapped = explorer_tests.mapped
world = persistence.world
pytestmark = persistence.pytestmark


def register(mapped):
    # Associations name exact catalogue entries rather than a whole Product family.
    world, *_, product, successor = mapped
    world.db.add_all(
        [
            DataProductUseCase(data_product_id=p.id, use_case_id=world.case.id)
            for p in (product, successor)
        ]
    )
    world.db.flush()
    return world, product, successor


def test_versions_shared_assets_and_typed_paths(mapped):
    # Shared tables and semantic concepts deduplicate while both registered major entries remain visible.
    world, product, successor = register(mapped)
    graph = read_use_case_explorer(world.db, world.requester, world.case.id)
    assert (
        graph.root_id == f"use_case:{world.case.id}" and graph.root_kind == "use_case"
    )
    assert graph.counts == {
        "business": 2,
        "logical": 2,
        "physical": 2,
        "product": 2,
        "use_case": 1,
    }
    nodes = {node.id: node for node in graph.nodes}
    assert nodes[f"product:{product.id}"].version == "1.0.0"
    assert nodes[f"product:{successor.id}"].version != "1.0.0"
    assert all(edge.source in nodes and edge.target in nodes for edge in graph.edges)
    assert all(
        edge.relationship == "consumed_by"
        for edge in graph.edges
        if edge.target == graph.root_id
    )
    assert all(
        node.route == f"products/{node.object_id}"
        for node in graph.nodes
        if node.lane == "product"
    )
    assert any(
        edge.relationship == "column_of" and "not specified" in edge.evidence
        for edge in graph.edges
    )


def test_no_sibling_use_cases_or_unregistered_products(mapped):
    # Registration is one bounded traversal, without expanding other consumers of a shared Product.
    world, product, successor = register(mapped)
    other = UseCase(
        name="Other consumer",
        description="Unrelated registration",
        business_objective="Different objective",
        type="defensive",
        status="active",
        domain_id=product.domain_id,
        use_case_owner_id=world.owner.id,
    )
    world.db.add(other)
    world.db.flush()
    world.db.add(DataProductUseCase(data_product_id=product.id, use_case_id=other.id))
    world.db.flush()
    graph = read_use_case_explorer(world.db, world.requester, world.case.id)
    assert f"use_case:{other.id}" not in {node.id for node in graph.nodes}
    assert graph.counts["use_case"] == 1
    graph = read_use_case_explorer(world.db, world.requester, other.id)
    assert f"product:{successor.id}" not in {node.id for node in graph.nodes}
    assert graph.counts["product"] == 1


def test_unregistered_use_case_is_complete_and_unknown_is_opaque(mapped):
    # A valid empty visit retains its Use Case instead of borrowing Products from names or domains.
    world, _, _, _, _, _, _, _, product, _ = mapped
    empty = UseCase(
        name="Unmapped",
        description="",
        business_objective="",
        type="defensive",
        status="proposed",
        domain_id=product.domain_id,
        use_case_owner_id=world.owner.id,
    )
    world.db.add(empty)
    world.db.flush()
    graph = read_use_case_explorer(world.db, world.requester, empty.id)
    assert len(graph.nodes) == 1 and graph.edges == [] and graph.complete
    assert graph.counts["use_case"] == 1 and graph.counts["product"] == 0
    with pytest.raises(HTTPException) as error:
        read_use_case_explorer(world.db, world.requester, 99999999)
    assert error.value.status_code == 404


def test_private_and_unpublished_semantics_do_not_leak(mapped):
    # Product membership remains useful without exposing private Business names or hidden Logical intermediates.
    world, product, _ = register(mapped)
    _, obj, _, model, *_ = mapped
    collection = world.db.get(Glossary, obj.glossary_id)
    collection.status = "private"
    collection.glossary_owner_id = world.owner.id
    world.requester.role = "guest"
    world.db.flush()
    graph = read_use_case_explorer(world.db, world.requester, world.case.id)
    assert (
        graph.counts["business"] == 0 and collection.name not in graph.model_dump_json()
    )
    model.status = "draft"
    world.db.flush()
    graph = read_use_case_explorer(world.db, world.requester, world.case.id)
    assert graph.counts["logical"] == 0 and graph.counts["physical"] == 2
    assert model.name not in graph.model_dump_json()


def test_bulk_reads_do_not_grow_per_registered_product(mapped):
    # Additional independent Products and Assets require the same bulk stages, not one traversal per Product.
    world, product, _ = register(mapped)
    table = mapped[6]
    for index in range(5):
        extra = DataProduct(
            name=f"Extra {index}",
            definition="Explicit sample registration",
            type=product.type,
            update_frequency=product.update_frequency,
            domain_id=product.domain_id,
            data_product_owner_id=world.owner.id,
            certification_status=False,
        )
        asset = Asset(name=f"Extra table {index}", asset_type_id=table.asset_type_id)
        world.db.add_all([extra, asset])
        world.db.flush()
        world.db.add_all(
            [
                DataProductAsset(data_product_id=extra.id, asset_id=asset.id),
                DataProductUseCase(data_product_id=extra.id, use_case_id=world.case.id),
            ]
        )
    world.db.flush()
    statements = []

    def count(*args):
        # Query budget is independent of the number of registered Product cards.
        statements.append(args[2])

    engine = world.db.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        graph = read_use_case_explorer(world.db, world.requester, world.case.id)
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert graph.counts["product"] == 7 and graph.counts["physical"] == 7
    assert len(statements) <= 24


def test_limits_fail_instead_of_truncating_the_use_case_graph(mapped, monkeypatch):
    # Limit failures remain distinct from an authorized empty registration list.
    import app.business_terms.explorer as service

    world, _, _ = register(mapped)
    monkeypatch.setattr(service, "MAX_NODES", 1)
    with pytest.raises(HTTPException) as error:
        read_use_case_explorer(world.db, world.requester, world.case.id)
    assert error.value.status_code == 422


def test_anonymous_explorer_filters_unpublished_products_and_private_terms(mapped):
    # Public traversal keeps registered published entries while excluding private semantic context.
    world, product, successor = register(mapped)
    successor.status = "build"
    world.db.flush()
    graph = read_use_case_explorer(world.db, None, world.case.id)
    assert f"product:{product.id}" in {node.id for node in graph.nodes}
    assert f"product:{successor.id}" not in {node.id for node in graph.nodes}
    for glossary in world.db.query(Glossary).all():
        glossary.status = "private"
    world.db.flush()
    graph = read_use_case_explorer(world.db, None, world.case.id)
    assert graph.counts["business"] == 0
    assert all(
        edge.source in {n.id for n in graph.nodes}
        and edge.target in {n.id for n in graph.nodes}
        for edge in graph.edges
    )


@pytest.mark.parametrize("prefix", ["/public", "/api/public"])
def test_anonymous_use_case_tabs_api(mapped, monkeypatch, prefix):
    # The public API exposes both read contracts without accepting writes or bypassing private mode.
    world, product, _ = register(mapped)
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "public")
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: world.db
    try:
        with TestClient(app) as client:
            base = f"{prefix}/use-cases/{world.case.id}"
            response = client.get(f"{base}/explorer")
            assert response.status_code == 200, response.text
            assert response.headers["cache-control"] == "no-store"
            assert f"product:{product.id}" in {
                n["id"] for n in response.json()["nodes"]
            }
            response = client.get(f"{base}/activities")
            assert response.status_code == 200, response.text
            assert response.json()[0]["name"] == "Test activity"
            assert response.json()[0]["inherits_owner"] is True
            assert response.json()[0]["owner"]["id"] == world.case.use_case_owner_id
            for tab in ("activities", "explorer"):
                assert client.get(f"{prefix}/use-cases/999999/{tab}").status_code == 404
                assert client.post(f"{base}/{tab}", json={}).status_code == 405
            assert (
                client.post(
                    f"/api/use-cases/{world.case.id}/activities", json={}
                ).status_code
                == 401
            )
            monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "private")
            assert client.get(f"{base}/activities").status_code == 401
            assert client.get(f"{base}/explorer").status_code == 401
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)
