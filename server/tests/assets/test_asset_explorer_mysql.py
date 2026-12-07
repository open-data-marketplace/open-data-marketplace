"""Exact physical starting subjects preserve semantic visibility and membership evidence."""

import pytest
from fastapi import HTTPException
from sqlalchemy import event

from app.assets.model import Asset
from app.business_terms.explorer import read_asset_explorer
from app.data_products.model import DataProductUseCase
from app.glossaries.model import Glossary
from tests.business_terms import test_business_explorer_mysql as explorer_tests
from tests.data_use_contracts import test_data_use_contracts_mysql as persistence

world = persistence.world
mapped = explorer_tests.mapped
pytestmark = persistence.pytestmark


def test_table_root_reverse_mappings_and_exact_product_versions(mapped):
    # Table context includes its explicit Entity and Business Object, without expanding Columns or siblings.
    world, obj, _, _, entity, _, table, column, product, successor = mapped
    graph = read_asset_explorer(world.db, world.requester, table.id)
    nodes = {node.id: node for node in graph.nodes}
    assert graph.root_id == f"asset:{table.id}" and graph.root_kind == "asset"
    assert graph.root_object_id == table.id
    assert {
        f"business:{obj.id}",
        f"logical_entity:{entity.id}",
        f"product:{product.id}",
        f"product:{successor.id}",
    } <= nodes.keys()
    assert f"asset:{column.id}" not in nodes
    assert nodes[graph.root_id].kind == "table"
    assert all(edge.source in nodes and edge.target in nodes for edge in graph.edges)
    assert graph.counts["product"] == 2 and graph.counts["physical"] == 1


def test_column_root_direct_and_parent_table_membership(mapped):
    # Explicit Column scope and parent-only registration retain separate edges and explanations.
    world, _, attr, _, _, attribute, table, column, product, successor = mapped
    graph = read_asset_explorer(world.db, world.requester, column.id)
    nodes = {node.id: node for node in graph.nodes}
    edges = {
        (edge.source, edge.target, edge.relationship): edge for edge in graph.edges
    }
    assert nodes[graph.root_id].parent == table.name
    assert (
        f"business:{attr.id}" in nodes and f"logical_attribute:{attribute.id}" in nodes
    )
    assert (graph.root_id, f"product:{product.id}", "included_in") in edges
    assert (graph.root_id, f"asset:{table.id}", "column_of") in edges
    parent = edges[f"asset:{table.id}", f"product:{successor.id}", "included_in"]
    assert "not specified" in parent.evidence
    assert (graph.root_id, f"product:{successor.id}", "included_in") not in edges
    assert graph.counts["physical"] == 2


def test_private_and_unpublished_semantics_do_not_leak(mapped):
    # Hiding Business context or a Logical Model never hides readable physical membership or bypasses ancestors.
    world, obj, _, model, _, _, table, _, _, _ = mapped
    collection = world.db.get(Glossary, obj.glossary_id)
    collection.status = "private"
    collection.glossary_owner_id = world.owner.id
    world.requester.role = "guest"
    world.db.flush()
    graph = read_asset_explorer(world.db, world.requester, table.id)
    assert (
        graph.counts["business"] == 0 and collection.name not in graph.model_dump_json()
    )
    model.status = "draft"
    world.db.flush()
    graph = read_asset_explorer(world.db, world.requester, table.id)
    assert graph.counts["logical"] == 0 and model.name not in graph.model_dump_json()
    assert graph.counts["product"] == 2


def test_unmapped_asset_retains_root_and_counts(mapped):
    # Unsupported semantic levels and unassociated Assets still have a useful inspector, with no inferred links.
    world, _, _, _, _, _, table, _, _, _ = mapped
    asset = Asset(name="Unmapped", asset_type_id=table.asset_type_id)
    world.db.add(asset)
    world.db.flush()
    graph = read_asset_explorer(world.db, world.requester, asset.id)
    assert len(graph.nodes) == 1 and graph.edges == []
    assert graph.counts == {
        "business": 0,
        "logical": 0,
        "physical": 1,
        "product": 0,
        "use_case": 0,
    }
    assert graph.complete


def test_consumption_queries_and_display_limits(mapped, monkeypatch):
    # Consumption retains registered exact Product entries, and catalogue reads stay bounded in bulk.
    import app.business_terms.explorer as service

    world, _, _, _, _, _, table, _, _, successor = mapped
    world.db.add(
        DataProductUseCase(data_product_id=successor.id, use_case_id=world.case.id)
    )
    world.db.flush()
    statements = []

    def count(*args):
        # Measure graph reads independently of how many paths converge.
        statements.append(args[2])

    engine = world.db.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        graph = read_asset_explorer(world.db, world.requester, table.id)
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert len(statements) <= 20 and graph.counts["use_case"] == 1
    assert any(edge.relationship == "consumed_by" for edge in graph.edges)
    monkeypatch.setattr(service, "MAX_NODES", 1)
    with pytest.raises(HTTPException) as failure:
        read_asset_explorer(world.db, world.requester, table.id)
    assert failure.value.status_code == 422


def test_missing_asset_and_disabled_reader(mapped):
    # Reusable reads enforce the same missing-record and enabled-member rules as the endpoint.
    world, _, _, _, _, _, table, _, _, _ = mapped
    with pytest.raises(HTTPException) as failure:
        read_asset_explorer(world.db, world.requester, 99999999)
    assert failure.value.status_code == 404
    world.requester.is_disabled = True
    with pytest.raises(HTTPException) as failure:
        read_asset_explorer(world.db, world.requester, table.id)
    assert failure.value.status_code == 401
