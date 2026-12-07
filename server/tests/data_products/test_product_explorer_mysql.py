"""Product starting subjects preserve exact release scope and persisted semantic evidence."""

from copy import deepcopy

import pytest
from fastapi import HTTPException
from sqlalchemy import event, select

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.business_terms.explorer import read_product_explorer
from app.data_products.model import (
    DataProductAsset,
    DataProductRelease,
    DataProductUseCase,
)
from app.glossaries.model import Glossary
from tests.business_terms import test_business_explorer_mysql as explorer_tests
from tests.data_products.test_product_publications_mysql import publish
from tests.data_use_contracts import test_data_use_contracts_mysql as persistence
from tests.publication_fixture import complete_fixture_output_inventory

mapped = explorer_tests.mapped
world = persistence.world
pytestmark = persistence.pytestmark


def test_exact_version_and_both_semantic_levels(mapped):
    # Table and Column implementation mappings can share numeric IDs without sharing their graph identities.
    world, obj, attr, _, entity, attribute, table, column, product, successor = mapped
    graph = read_product_explorer(world.db, world.requester, product.id)
    assert (
        graph.root_id == f"product:{product.id}" and graph.root_kind == "data_product"
    )
    nodes = {n.id: n for n in graph.nodes}
    assert nodes[graph.root_id].version == "1.0.0"
    assert nodes[graph.root_id].route == f"products/{product.id}"
    assert f"product:{successor.id}" not in nodes
    assert f"business:{obj.id}" in nodes and f"business:{attr.id}" in nodes
    edges = {(e.source, e.target, e.relationship) for e in graph.edges}
    assert (
        f"logical_entity:{entity.id}",
        f"asset:{table.id}",
        "implemented_by",
    ) in edges
    assert (
        f"logical_attribute:{attribute.id}",
        f"asset:{column.id}",
        "implemented_by",
    ) in edges
    assert all(e.source in nodes and e.target in nodes for e in graph.edges)
    assert graph.counts["product"] == 1 and graph.counts["logical"] == 2


def test_parent_table_membership_never_claims_column_exposure(mapped):
    # A table-only major version shows its evidenced Column-of path, without a direct Column inclusion.
    world, _, _, _, _, attribute, table, column, product, successor = mapped
    graph = read_product_explorer(world.db, world.requester, successor.id)
    edges = {(e.source, e.target, e.relationship): e for e in graph.edges}
    assert (f"asset:{column.id}", f"asset:{table.id}", "column_of") in edges
    assert (f"asset:{table.id}", graph.root_id, "included_in") in edges
    assert (f"asset:{column.id}", graph.root_id, "included_in") not in edges
    assert f"product:{product.id}" not in {n.id for n in graph.nodes}
    assert f"logical_attribute:{attribute.id}" in {n.id for n in graph.nodes}
    assert any("not specified" in e.evidence for e in graph.edges)


def test_published_column_projection_excludes_other_table_columns(mapped):
    # An authoritative new major exposes a different column; table association cannot reintroduce the excluded one.
    world, _, _, _, _, attribute, table, column, product, successor = mapped
    db = world.db
    release = db.scalar(
        select(DataProductRelease).where(
            DataProductRelease.data_product_id == product.id
        )
    )
    doc = deepcopy(release.declaration)
    allowed = Asset(
        name="allowed",
        asset_type_id=column.asset_type_id,
        source_system_id=table.source_system_id,
        external_qualified_name=table.external_qualified_name + "/allowed",
        metadata_json={
            "native_type": "decimal(10,2)",
            "nullable": True,
            "precision": 10,
            "scale": 2,
            "constraints": [],
        },
    )
    db.add(allowed)
    db.flush()
    contains = db.scalar(
        select(AssetRelationshipType.id).where(AssetRelationshipType.code == "contains")
    )
    db.add(
        AssetRelationship(
            source_asset_id=table.id,
            target_asset_id=allowed.id,
            relationship_type_id=contains,
        )
    )
    # Initial adoption requires the declaration to match this major entry's explicit output membership.
    db.add(DataProductAsset(data_product_id=successor.id, asset_id=allowed.id))
    successor.ownership_acknowledged = True
    db.flush()
    complete_fixture_output_inventory(db, table)
    doc["version"] = "2.0.0"
    doc["name"] = successor.name
    doc["description"] = {"purpose": successor.definition}
    doc["outputPorts"][0]["customProperties"][0]["value"]["elements"] = [
        {
            "logical_name": "table",
            "kind": "table",
            "qualified_name": table.external_qualified_name,
        },
        {
            "logical_name": "allowed",
            "kind": "column",
            "qualified_name": allowed.external_qualified_name,
            "parent": "table",
        },
    ]
    publish(world, successor, doc)
    # Simulate the fresh read transaction used by the next browser request after publication.
    db.expire_all()
    graph = read_product_explorer(db, world.requester, successor.id)
    identities = {n.id for n in graph.nodes}
    assert (
        f"asset:{allowed.id}" in identities and f"asset:{column.id}" not in identities
    )
    assert f"logical_attribute:{attribute.id}" not in identities
    assert next(n for n in graph.nodes if n.id == graph.root_id).version == "2.0.0"


def test_assets_without_logical_mappings_and_empty_product_are_useful(mapped):
    # Product membership remains visible independently of semantic mappings, while an empty Product retains its root.
    world, *_ = mapped
    graph = read_product_explorer(world.db, world.requester, world.products[1].id)
    assert len(graph.nodes) == 1 and graph.edges == []
    assert graph.counts["product"] == 1 and graph.counts["physical"] == 0
    with pytest.raises(HTTPException) as failure:
        read_product_explorer(world.db, world.requester, 99999999)
    assert failure.value.status_code == 404


def test_hidden_semantics_and_private_collections_do_not_leak(mapped):
    # Published Assets remain readable without bypassing private Business context or a hidden Logical Model.
    world, obj, _, model, _, _, _, _, product, _ = mapped
    collection = world.db.get(Glossary, obj.glossary_id)
    collection.status = "private"
    collection.glossary_owner_id = world.owner.id
    world.requester.role = "guest"
    world.db.flush()
    graph = read_product_explorer(world.db, world.requester, product.id)
    assert graph.counts["business"] == 0
    assert collection.name not in graph.model_dump_json()
    model.status = "draft"
    world.db.flush()
    graph = read_product_explorer(world.db, world.requester, product.id)
    assert graph.counts["logical"] == 0 and graph.counts["physical"] == 2
    assert model.name not in graph.model_dump_json()


def test_consumption_stays_on_selected_entry_and_queries_are_bounded(mapped):
    # Registered Use Cases belong to exact Product IDs and never imply access or sibling consumption.
    world, _, _, _, _, _, _, _, product, successor = mapped
    world.db.add(
        DataProductUseCase(data_product_id=successor.id, use_case_id=world.case.id)
    )
    world.db.flush()
    statements = []

    def count(*args):
        # Track catalogue reads independently of graph size or convergent paths.
        statements.append(args[2])

    engine = world.db.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        graph = read_product_explorer(world.db, world.requester, product.id)
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert graph.counts["use_case"] == 0 and len(statements) <= 20
    graph = read_product_explorer(world.db, world.requester, successor.id)
    assert graph.counts["use_case"] == 1
    assert any(
        e.relationship == "consumed_by" and "does not prove" in e.evidence
        for e in graph.edges
    )


def test_product_graph_limit_is_a_failure_not_truncation(mapped, monkeypatch):
    # A bounded visit fails clearly rather than returning an apparently complete partial map.
    import app.business_terms.explorer as service

    world, _, _, _, _, _, _, _, product, _ = mapped
    monkeypatch.setattr(service, "MAX_NODES", 1)
    with pytest.raises(HTTPException) as failure:
        read_product_explorer(world.db, world.requester, product.id)
    assert failure.value.status_code == 422
