"""Persisted evidence, version identity and visibility for Business layer exploration."""

import pytest
from fastapi import HTTPException
from sqlalchemy import event, select

from app.assets.model import Asset
from app.business_terms.explorer import parent_membership_allowed, read_explorer
from app.business_terms.models.term import BusinessTerm
from app.business_terms.reference_service import create_reference
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductRelease,
    DataProductUseCase,
)
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.logical_data_models.model import (
    BusinessAttributeLogicalAttributeMapping,
    BusinessObjectLogicalEntityMapping,
    LogicalAttribute,
    LogicalAttributeAssetMapping,
    LogicalDataModel,
    LogicalEntity,
    LogicalEntityAssetMapping,
)
from tests.data_products.test_product_publications_mysql import catalog, publish
from tests.data_use_contracts import test_data_use_contracts_mysql as persistence

world = persistence.world
pytestmark = persistence.pytestmark


@pytest.fixture(params=["business_object", "business_attribute"])
def adoption_graph(mapped, request):
    # Three independently recorded local implementations share meaning, not mapping identities.
    world, obj, attr, _, _, _, table, column, _, product = mapped
    source = obj if request.param == "business_object" else attr
    original_role = world.requester.role
    world.requester.role = "admin"
    branches = []
    for index in range(3):
        domain = Domain(
            name=f"Implementation {index}",
            description="",
            functional_owner_id=world.requester.id,
        )
        world.db.add(domain)
        world.db.flush()
        collection = Glossary(
            name=f"Local {index}",
            description="",
            domain_id=domain.id,
            glossary_owner_id=world.requester.id,
            is_collection=True,
        )
        model = LogicalDataModel(
            name=f"Model {index}",
            code=f"LOCAL-{source.id}-{index}",
            status="published",
            data_domain_id=domain.id,
        )
        world.db.add_all([collection, model])
        world.db.flush()
        local = create_reference(
            world.db, collection.id, source.id, world.requester, commit=False
        )
        entity = LogicalEntity(
            name=f"Entity {index}",
            code=f"ENTITY-{index}",
            logical_data_model_id=model.id,
            status="published",
        )
        world.db.add(entity)
        world.db.flush()
        if source.kind == "business_attribute":
            logical = LogicalAttribute(
                name=f"local_indicator_{index}",
                code=f"INDICATOR-{index}",
                logical_entity_id=entity.id,
                status="published",
            )
            world.db.add(logical)
            world.db.flush()
            mapping = BusinessAttributeLogicalAttributeMapping(
                business_term_id=local.id, logical_attribute_id=logical.id
            )
        else:
            logical = entity
            mapping = BusinessObjectLogicalEntityMapping(
                business_term_id=local.id, logical_entity_id=logical.id
            )
        world.db.add(mapping)
        asset = None
        if index != 2:
            asset = Asset(
                name=f"physical_implementation_{index}",
                asset_type_id=(
                    table if source.kind == "business_object" else column
                ).asset_type_id,
            )
            world.db.add(asset)
            world.db.flush()
            implementation = (
                LogicalEntityAssetMapping(
                    logical_entity_id=logical.id, asset_id=asset.id
                )
                if source.kind == "business_object"
                else LogicalAttributeAssetMapping(
                    logical_attribute_id=logical.id, asset_id=asset.id
                )
            )
            world.db.add_all(
                [
                    implementation,
                    DataProductAsset(data_product_id=product.id, asset_id=asset.id),
                ]
            )
        branches.append((local, logical, asset, collection))
    world.requester.role = original_role
    world.db.flush()
    return world, source, branches


def test_reference_views_preserve_local_mapping_identity_and_partial_paths(
    adoption_graph,
):
    # Local mode expands just the selected identity; cross-domain expands only explicit references.
    world, source, branches = adoption_graph
    local, logical, asset, _ = branches[0]
    graph = read_explorer(world.db, world.requester, local.id)
    assert {node.object_id for node in graph.nodes if node.lane == "business"} == {
        source.id,
        local.id,
    }
    logical_id = f"{'logical_entity' if source.kind == 'business_object' else 'logical_attribute'}:{logical.id}"
    assert {
        (edge.source, edge.target)
        for edge in graph.edges
        if edge.relationship == "represented_by"
    } == {(f"business:{local.id}", logical_id)}
    assert any(
        edge.source == f"business:{source.id}"
        and edge.target == f"business:{local.id}"
        and edge.relationship == "imported_into"
        for edge in graph.edges
    )
    assert graph.selected_business_id == f"business:{local.id}"
    assert graph.root_id == f"business:{source.id}"
    business = next(
        node
        for node in graph.nodes
        if node.object_id == local.id and node.lane == "business"
    )
    assert business.is_imported and business.origin is not None
    assert business.collection is not None
    assert business.origin.collection.id == source.glossary_id
    assert business.collection.id == local.glossary_id
    assert business.domain == "Implementation 0"
    assert all(
        f"business:{local.id}" in node.branch_ids
        for node in graph.nodes
        if node.lane != "business"
    )

    cross = read_explorer(world.db, world.requester, local.id, "cross_domain")
    assert len([node for node in cross.nodes if node.is_imported]) == 3
    assert (
        len([edge for edge in cross.edges if edge.relationship == "imported_into"]) == 3
    )
    assert {
        edge.target for edge in cross.edges if edge.relationship == "imported_into"
    } == {f"business:{branch[0].id}" for branch in branches}
    partial_id = f"{'logical_entity' if source.kind == 'business_object' else 'logical_attribute'}:{branches[2][1].id}"
    assert any(node.id == partial_id for node in cross.nodes)
    assert not any(
        edge.source == partial_id and edge.relationship == "implemented_by"
        for edge in cross.edges
    )
    assert cross.counts["business"] == 4
    assert cross.counts["logical"] == 4
    assert any(
        edge.source == logical_id
        and edge.target == f"asset:{asset.id}"
        and edge.relationship == "implemented_by"
        for edge in cross.edges
    )


def test_cross_domain_excludes_private_adoptions_and_equal_names(adoption_graph):
    # Equal names and an inaccessible local Collection never establish adoption or expose its name.
    world, source, branches = adoption_graph
    world.requester.role = "guest"
    hidden = branches[1][3]
    hidden.status = "private"
    hidden.glossary_owner_id = world.owner.id
    lookalike = BusinessTerm(
        name=source.name,
        definition="Unrelated",
        kind=source.kind,
        glossary_id=branches[0][3].id,
        business_term_owner_id=world.requester.id,
    )
    world.db.add(lookalike)
    world.db.flush()
    graph = read_explorer(world.db, world.requester, source.id, "cross_domain")
    identities = {node.id for node in graph.nodes}
    assert f"business:{lookalike.id}" not in identities
    assert f"business:{branches[1][0].id}" not in identities
    authority = next(node for node in graph.nodes if node.id == graph.root_id)
    assert {item.id for item in authority.adopted_collections} == {
        branches[0][3].id,
        branches[2][3].id,
    }
    assert hidden.name not in graph.model_dump_json()
    with pytest.raises(HTTPException) as caught:
        read_explorer(world.db, world.requester, branches[1][0].id)
    assert caught.value.status_code == 404


def test_cross_domain_consumption_follows_only_reached_memberships(adoption_graph):
    # A convergent Product keeps both evidenced branches, never the incomplete third branch.
    world, source, branches = adoption_graph
    products = list(
        world.db.scalars(select(DataProduct).where(DataProduct.status == "build"))
    )
    product = next(product for product in products if product.major_version == 2)
    world.db.add(
        DataProductUseCase(data_product_id=product.id, use_case_id=world.case.id)
    )
    world.db.flush()
    graph = read_explorer(world.db, world.requester, source.id, "cross_domain")
    consumer = next(
        node for node in graph.nodes if node.id == f"use_case:{world.case.id}"
    )
    assert {f"business:{branches[index][0].id}" for index in (0, 1)} <= set(
        consumer.branch_ids
    )
    assert f"business:{branches[2][0].id}" not in consumer.branch_ids
    assert any(
        edge.source == f"product:{product.id}"
        and edge.target == consumer.id
        and edge.relationship == "consumed_by"
        for edge in graph.edges
    )
    for _, _, asset, _ in branches[:2]:
        assert asset is not None
        assert any(
            edge.source == f"asset:{asset.id}"
            and edge.target == f"product:{product.id}"
            and edge.relationship == "included_in"
            for edge in graph.edges
        )


def test_cross_domain_read_count_is_constant_and_historical_sources_resolve(
    adoption_graph,
):
    # Counting SQL in fresh sessions includes metadata and authority loads, not warm ORM identity caches.
    world, source, branches = adoption_graph
    from sqlalchemy.orm import Session

    statements = []

    def count(*args):
        statements.append(args[2])

    bind = world.db.get_bind()
    event.listen(bind, "before_cursor_execute", count)
    try:
        with Session(
            bind=world.db.connection(), join_transaction_mode="create_savepoint"
        ) as fresh:
            read_explorer(
                fresh,
                fresh.get_one(type(world.requester), world.requester.id),
                source.id,
                "cross_domain",
            )
        budget = len(statements)
        statements.clear()
        with Session(
            bind=world.db.connection(), join_transaction_mode="create_savepoint"
        ) as fresh:
            read_explorer(
                fresh,
                fresh.get_one(type(world.requester), world.requester.id),
                branches[0][0].id,
                "local",
            )
        assert budget <= len(statements) + 1
        assert budget <= 20
    finally:
        event.remove(bind, "before_cursor_execute", count)
    source.archived = True
    world.db.flush()
    graph = read_explorer(world.db, world.requester, branches[0][0].id)
    assert all(node.archived for node in graph.nodes if node.lane == "business")


@pytest.fixture
def mapped(world):
    # A published product has explicit table/column scope; a successor registers just the table.
    db = world.db
    product, table, column, declaration = catalog(world)
    publish(world, product, declaration)
    glossary = Glossary(
        name="Mortgage concepts",
        description="",
        domain_id=product.domain_id,
        glossary_owner_id=world.requester.id,
        status="public",
    )
    model = LogicalDataModel(name="Mortgage Model", code="EXPLORER", status="published")
    db.add_all([glossary, model])
    db.flush()
    entity = LogicalEntity(
        name="Collateral",
        code="COLLATERAL",
        logical_data_model_id=model.id,
        status="published",
    )
    db.add(entity)
    db.flush()
    attribute = LogicalAttribute(
        name="Accepted value",
        code="VALUE",
        logical_entity_id=entity.id,
        status="published",
        data_type="Decimal",
    )
    obj = BusinessTerm(
        name="Collateral",
        definition="A pledged asset",
        kind="business_object",
        status="draft",
        glossary_id=glossary.id,
        business_term_owner_id=world.requester.id,
    )
    attr = BusinessTerm(
        name="Accepted collateral value",
        definition="Accepted valuation",
        kind="business_attribute",
        status="draft",
        glossary_id=glossary.id,
        business_term_owner_id=world.requester.id,
    )
    successor = DataProduct(
        name="Mortgage Risk Data",
        definition="Risk assessment",
        type=product.type,
        update_frequency=product.update_frequency,
        domain_id=product.domain_id,
        data_product_owner_id=world.owner.id,
        certification_status=False,
        family_id=product.family_id,
        major_version=2,
        predecessor_id=product.id,
        status="build",
    )
    db.add_all([attribute, obj, attr, successor])
    db.flush()
    db.add_all(
        [
            BusinessObjectLogicalEntityMapping(
                business_term_id=obj.id, logical_entity_id=entity.id
            ),
            BusinessAttributeLogicalAttributeMapping(
                business_term_id=attr.id, logical_attribute_id=attribute.id
            ),
            LogicalEntityAssetMapping(logical_entity_id=entity.id, asset_id=table.id),
            LogicalAttributeAssetMapping(
                logical_attribute_id=attribute.id, asset_id=column.id
            ),
            DataProductAsset(data_product_id=successor.id, asset_id=table.id),
        ]
    )
    db.flush()
    return world, obj, attr, model, entity, attribute, table, column, product, successor


def test_object_four_layers_and_exact_versions(mapped):
    # The catalogue entry referenced by each association survives family convergence.
    world, obj, _, _, _, _, table, _, product, successor = mapped
    graph = read_explorer(world.db, world.requester, obj.id)
    assert graph.counts == {
        "business": 1,
        "logical": 1,
        "physical": 1,
        "product": 2,
        "use_case": 0,
    }
    products = {n.object_id: n for n in graph.nodes if n.lane == "product"}
    assert products[product.id].version == "1.0.0"
    assert products[successor.id].version == "2.0.0"
    assert {e.relationship for e in graph.edges} == {
        "represented_by",
        "implemented_by",
        "included_in",
    }
    assert all(
        e.source == f"asset:{table.id}"
        for e in graph.edges
        if e.relationship == "included_in"
    )


def test_attribute_direct_and_parent_table_evidence(mapped):
    # Column membership and table-only membership remain visibly different assertions.
    world, _, attr, _, _, _, table, column, product, successor = mapped
    graph = read_explorer(world.db, world.requester, attr.id)
    assert graph.counts == {
        "business": 1,
        "logical": 1,
        "physical": 2,
        "product": 2,
        "use_case": 0,
    }
    edges = {(e.source, e.target): e for e in graph.edges}
    assert (f"asset:{column.id}", f"product:{product.id}") in edges
    assert (f"asset:{table.id}", f"product:{successor.id}") in edges
    assert (
        "not specified"
        in edges[f"asset:{table.id}", f"product:{successor.id}"].evidence
    )
    assert edges[f"asset:{column.id}", f"asset:{table.id}"].relationship == "column_of"


def test_shared_product_preserves_all_paths_and_bulk_budget(mapped):
    # Two physical implementations converge onto one versioned product card without N+1 traversal.
    world, obj, _, _, entity, _, table, _, _, successor = mapped
    second = Asset(name="Collateral snapshot", asset_type_id=table.asset_type_id)
    world.db.add(second)
    world.db.flush()
    world.db.add_all(
        [
            LogicalEntityAssetMapping(logical_entity_id=entity.id, asset_id=second.id),
            DataProductAsset(data_product_id=successor.id, asset_id=second.id),
        ]
    )
    world.db.flush()
    statements = []

    def count(*args):
        # Track database reads independently of how many valid evidence paths converge.
        statements.append(args[2])

    engine = world.db.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        graph = read_explorer(world.db, world.requester, obj.id)
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert len([n for n in graph.nodes if n.id == f"product:{successor.id}"]) == 1
    assert {e.source for e in graph.edges if e.target == f"product:{successor.id}"} == {
        f"asset:{table.id}",
        f"asset:{second.id}",
    }
    assert len(statements) <= 14


def test_hidden_intermediate_and_unmapped_root(mapped):
    # An unpublished model cannot leak implementations, products, context or counts.
    world, obj, _, model, _, _, _, _, _, _ = mapped
    model.status = "draft"
    world.db.flush()
    graph = read_explorer(world.db, world.requester, obj.id)
    assert [n.id for n in graph.nodes] == [graph.root_id]
    assert graph.edges == []
    assert graph.counts == {
        "business": 1,
        "logical": 0,
        "physical": 0,
        "product": 0,
        "use_case": 0,
    }


def test_partial_logical_path_and_graph_limit(mapped, monkeypatch):
    # Retired implementation assertions leave the logical concept useful; limits fail explicitly.
    world, obj, _, _, _, _, _, _, _, _ = mapped
    mapping = world.db.scalar(select(LogicalEntityAssetMapping))
    mapping.status = "retired"
    world.db.flush()
    graph = read_explorer(world.db, world.requester, obj.id)
    monkeypatch.setattr("app.business_terms.explorer.MAX_NODES", 1)
    with pytest.raises(HTTPException) as caught:
        read_explorer(world.db, world.requester, obj.id)
    assert caught.value.status_code == 422
    assert graph.complete
    assert graph.counts == {
        "business": 1,
        "logical": 1,
        "physical": 0,
        "product": 0,
        "use_case": 0,
    }


def test_snapshot_projection_excludes_unlisted_columns():
    # Snapshot parent names resolve within the declaration; a different column is not exposed.
    release = DataProductRelease(
        schema_snapshot={
            "elements": {
                "table": {"asset_id": 10, "kind": "table"},
                "allowed": {"asset_id": 11, "kind": "column", "parent": "table"},
            }
        }
    )
    assert parent_membership_allowed(release, 11, 10)
    assert not parent_membership_allowed(release, 12, 10)
    assert parent_membership_allowed(None, 12, 10)


def test_private_collection_does_not_disclose_graph(mapped):
    # Product ownership cannot bypass the starting Collection's visibility boundary.
    world, obj, _, _, _, _, _, _, _, _ = mapped
    collection = world.db.get(Glossary, obj.glossary_id)
    collection.status = "private"
    world.db.flush()
    with pytest.raises(HTTPException) as caught:
        read_explorer(world.db, world.owner, obj.id)
    assert caught.value.status_code == 404


def test_endpoint_contract_and_unsupported_kind(mapped):
    # The HTTP contract uses the same checked traversal and refuses generic Business Terms.
    from fastapi.testclient import TestClient

    from app.core.database.session import get_db
    from app.core.dependencies import get_current_user
    from app.main import app

    world, obj, _, _, _, _, _, _, _, _ = mapped
    app.dependency_overrides[get_current_user] = lambda: world.requester
    app.dependency_overrides[get_db] = lambda: world.db
    try:
        with TestClient(app) as client:
            response = client.get(f"/business-terms/{obj.id}/explorer")
            assert response.status_code == 200
            assert response.json()["root_kind"] == "business_object"
            assert response.json()["lineage_view"] == "local"
            cross = client.get(f"/business-terms/{obj.id}/explorer?view=cross_domain")
            assert cross.status_code == 200
            assert cross.json()["lineage_view"] == "cross_domain"
            assert (
                client.get(
                    f"/business-terms/{obj.id}/explorer?view=unknown"
                ).status_code
                == 422
            )
            obj.kind = "business_term"
            world.db.flush()
            assert client.get(f"/business-terms/{obj.id}/explorer").status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_registered_use_cases_deduplicate_and_preserve_exact_version_paths(mapped):
    # One Use Case shared by two major entries retains both associations and one inspector record.
    world, obj, _, _, _, _, _, _, product, successor = mapped
    world.db.add_all(
        [
            DataProductUseCase(data_product_id=product.id, use_case_id=world.case.id),
            DataProductUseCase(data_product_id=successor.id, use_case_id=world.case.id),
        ]
    )
    world.db.flush()
    graph = read_explorer(world.db, world.requester, obj.id)
    cases = [node for node in graph.nodes if node.kind == "use_case"]
    assert (
        len(cases) == graph.counts["use_case"] == graph.counts_by_kind["use_case"] == 1
    )
    assert cases[0].object_id == world.case.id
    assert cases[0].business_objective == world.case.business_objective
    assert cases[0].route == f"use-cases/{world.case.id}"
    edges = [edge for edge in graph.edges if edge.relationship == "consumed_by"]
    assert {edge.source for edge in edges} == {
        f"product:{product.id}",
        f"product:{successor.id}",
    }
    assert all(
        edge.target == cases[0].id and "does not prove" in edge.evidence
        for edge in edges
    )


def test_unreachable_product_does_not_disclose_use_cases(mapped):
    # Product family similarity cannot expose a Use Case from an unrelated membership path.
    world, obj, _, model, _, _, _, _, _, _ = mapped
    world.db.add(
        DataProductUseCase(
            data_product_id=world.products[1].id, use_case_id=world.case.id
        )
    )
    world.db.flush()
    assert read_explorer(world.db, world.requester, obj.id).counts["use_case"] == 0
    model.status = "draft"
    world.db.flush()
    graph = read_explorer(world.db, world.requester, obj.id)
    assert len(graph.nodes) == 1
    assert graph.counts["use_case"] == 0
