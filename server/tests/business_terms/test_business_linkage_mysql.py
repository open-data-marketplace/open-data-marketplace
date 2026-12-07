"""The three-lane contract follows persisted semantic assertions on isolated PostgreSQL."""

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from app.assets.history_service import finalize_history_unit, stage_existing_many
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.audit.service import set_audit_actor
from app.business_terms.asset_mapping import BusinessTermAssetMapping
from app.business_terms.asset_mapping_service import list_mapping_page
from app.business_terms.explorer import (
    read_asset_explorer,
    read_business_linkage,
    read_logical_explorer,
    read_product_explorer,
)
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.logical_data_models.model import (
    BusinessAttributeLogicalAttributeMapping,
    BusinessObjectLogicalEntityMapping,
    LogicalAttributeAssetMapping,
    LogicalDataModel,
    LogicalEntity,
    LogicalEntityAssetMapping,
)
from app.main import app
from app.source_systems.model import SourceSystem
from tests.business_terms import test_business_explorer_mysql as explorer_tests
from tests.data_use_contracts import test_data_use_contracts_mysql as persistence

world = persistence.world
mapped = explorer_tests.mapped
pytestmark = persistence.pytestmark


@pytest.fixture
def http(mapped):
    # HTTP and service checks use the same readable root and fixture-owned transaction.
    world = mapped[0]
    app.dependency_overrides[get_db] = lambda: world.db
    app.dependency_overrides[get_current_user] = lambda: world.requester
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.clear()


def test_object_contract_includes_persisted_assertions_only(mapped, http):
    # Stable Business Term identity anchors explicit representation and implementation edges.
    world, obj, _, model, entity, _, table, _, _, _ = mapped
    response = http.get(f"/business-terms/{obj.id}/linkage")
    assert response.status_code == 200
    graph = response.json()
    assert graph["schema_version"] == "1.0"
    assert graph["root"]["id"] == f"business:{obj.id}"
    assert graph["root"]["object_id"] == obj.id
    assert graph["root"]["is_root"] is True
    assert graph["root"]["collection"]["id"] == obj.glossary_id
    assert graph["completeness"] == {
        "complete": True,
        "scope": "authorized_direct_mappings",
        "context_depth": 3,
    }
    assert graph["summary"] == {
        "business_concepts": 1,
        "logical_concepts": 1,
        "physical_implementations": 1,
        "nodes": 3,
        "edges": 2,
        "by_kind": {"business_object": 1, "logical_entity": 1, "table": 1},
    }
    logical = next(n for n in graph["nodes"] if n["lane"] == "logical")
    assert logical["code"] == entity.code
    assert logical["logical_model"] == {
        "id": model.id,
        "name": model.name,
        "code": model.code,
    }
    physical = next(n for n in graph["nodes"] if n["lane"] == "physical")
    assert physical["object_id"] == table.id
    assert physical["asset_type"]["code"] == "table"
    representation = world.db.scalar(
        select(BusinessObjectLogicalEntityMapping).where(
            BusinessObjectLogicalEntityMapping.business_term_id == obj.id
        )
    )
    implementation = world.db.scalar(
        select(LogicalEntityAssetMapping).where(
            LogicalEntityAssetMapping.logical_entity_id == entity.id
        )
    )
    edges = {edge["relationship"]: edge for edge in graph["edges"]}
    assert edges["represented_by"]["mapping"] == {
        "table": representation.__tablename__,
        "id": representation.id,
        "mapping_type": representation.mapping_type,
    }
    assert edges["implemented_by"]["mapping"]["id"] == implementation.id
    assert edges["represented_by"]["label"] == "Represented by"
    assert edges["implemented_by"]["label"] == "Implemented by"
    ids = {node["id"] for node in graph["nodes"]}
    assert all(
        edge["source"] in ids and edge["target"] in ids for edge in graph["edges"]
    )
    assert not any(n["kind"] in ("data_product", "use_case") for n in graph["nodes"])


@pytest.mark.parametrize(
    "view",
    [
        "mapping_page",
        "linkage",
        "attribute_linkage",
        "asset",
        "product",
        "logical_entity",
        "logical_attribute",
    ],
)
def test_exclusion_preserves_explicit_governance_references(mapped, view):
    # Discovery eligibility does not erase reviewed meaning or its existing navigation targets.
    (
        world,
        obj,
        attribute,
        model,
        entity,
        logical_attribute,
        table,
        column,
        product,
        _,
    ) = mapped
    db = world.db
    db.add(BusinessTermAssetMapping(business_term_id=obj.id, asset_id=table.id))
    db.flush()
    set_audit_actor(db, world.requester)
    stage_existing_many(db, [table, column])
    table.scan_eligible = column.scan_eligible = False
    finalize_history_unit(db)
    db.commit()
    db.expire_all()

    if view == "mapping_page":
        page = list_mapping_page(db, world.requester, obj.id, offset=0, limit=25)
        assert page.total == 1
        assert [row.asset_id for row in page.items] == [table.id]
    elif view in ("linkage", "attribute_linkage"):
        graph = read_business_linkage(
            db, world.requester, attribute.id if view == "attribute_linkage" else obj.id
        )
        physical = [node for node in graph.nodes if node.lane == "physical"]
        assert [node.object_id for node in physical] == [
            column.id if view == "attribute_linkage" else table.id
        ]
        if view == "attribute_linkage":
            assert [parent.id for parent in physical[0].parent_assets] == [table.id]
    else:
        if view == "asset":
            graph = read_asset_explorer(db, world.requester, table.id)
        elif view == "product":
            graph = read_product_explorer(db, world.requester, product.id)
        else:
            graph = read_logical_explorer(
                db,
                world.requester,
                model.id,
                entity_id=entity.id if view == "logical_entity" else None,
                attribute_id=logical_attribute.id
                if view == "logical_attribute"
                else None,
            )
        assert any(edge.relationship == "implemented_by" for edge in graph.edges)
        assert any(
            node.object_id == (column.id if view == "logical_attribute" else table.id)
            for node in graph.nodes
            if node.lane == "physical"
        )
    assert db.scalar(select(Asset.id).where(Asset.id == table.id)) is None


def test_attribute_parents_are_context_not_mappings(mapped):
    # Neither the containing Entity nor the Table is a fourth graph node or an implied edge.
    world, _, attr, model, entity, attribute, table, column, _, _ = mapped
    attribute.data_type = "decimal"
    attribute.precision = 12
    attribute.scale = 2
    world.db.flush()
    graph = read_business_linkage(world.db, world.requester, attr.id)
    logical = next(n for n in graph.nodes if n.lane == "logical")
    physical = next(n for n in graph.nodes if n.lane == "physical")
    assert logical.parent_entity is not None
    assert logical.logical_model is not None
    assert logical.parent_entity.id == entity.id
    assert logical.logical_model.id == model.id
    assert logical.data_type == "decimal(12,2)"
    assert physical.object_id == column.id
    assert [parent.id for parent in physical.parent_assets] == [table.id]
    assert physical.data_type == "decimal(10,2)"
    assert graph.summary.by_kind == {
        "business_attribute": 1,
        "logical_attribute": 1,
        "column": 1,
    }
    assert len(graph.nodes) == 3
    assert {edge.relationship for edge in graph.edges} == {
        "represented_by",
        "implemented_by",
    }
    assert all(
        node.id not in (f"logical_entity:{entity.id}", f"asset:{table.id}")
        for node in graph.nodes
    )


def test_many_models_sources_and_shared_physical_identity(mapped):
    # Many-to-many assertions cross models and Source Systems without duplicating shared Assets.
    world, obj, _, _, entity, _, table, _, _, _ = mapped
    db = world.db
    model = LogicalDataModel(
        name="Additional Model", code="LINKAGE_SECOND", status="published"
    )
    db.add(model)
    db.flush()
    other = LogicalEntity(
        name="Collateral",
        code="OTHER",
        logical_data_model_id=model.id,
        status="published",
    )
    sources = [
        SourceSystem(
            code=f"LINKAGE_{i}", name=f"Linkage source {i}", source_type="test"
        )
        for i in range(2)
    ]
    db.add_all([other, *sources])
    db.flush()
    table.source_system_id = sources[0].id
    additional = Asset(
        name="Other collateral",
        asset_type_id=table.asset_type_id,
        source_system_id=sources[1].id,
    )
    db.add(additional)
    db.flush()
    db.add_all(
        [
            BusinessObjectLogicalEntityMapping(
                business_term_id=obj.id, logical_entity_id=other.id
            ),
            LogicalEntityAssetMapping(logical_entity_id=other.id, asset_id=table.id),
            LogicalEntityAssetMapping(
                logical_entity_id=entity.id, asset_id=additional.id
            ),
        ]
    )
    db.flush()
    db.expire_all()
    graph = read_business_linkage(db, world.requester, obj.id)
    assert (
        graph.summary.business_concepts,
        graph.summary.logical_concepts,
        graph.summary.physical_implementations,
    ) == (1, 2, 2)
    assert len(graph.edges) == 5
    assert len([n for n in graph.nodes if n.id == f"asset:{table.id}"]) == 1
    assert (
        len([edge for edge in graph.edges if edge.target == f"asset:{table.id}"]) == 2
    )
    assert {
        n.source_system.id
        for n in graph.nodes
        if n.lane == "physical" and n.source_system is not None
    } == {s.id for s in sources}
    assert (
        len(
            {
                n.logical_model.id
                for n in graph.nodes
                if n.lane == "logical" and n.logical_model is not None
            }
        )
        == 2
    )


@pytest.mark.parametrize("unmapped", [True, False])
def test_empty_and_partial_are_complete(mapped, unmapped):
    # Missing downstream assertions preserve the last evidenced concept without placeholders.
    world, obj, _, _, entity, _, _, _, _, _ = mapped
    if unmapped:
        mapping = world.db.scalar(
            select(BusinessObjectLogicalEntityMapping).where(
                BusinessObjectLogicalEntityMapping.business_term_id == obj.id
            )
        )
    else:
        mapping = world.db.scalar(
            select(LogicalEntityAssetMapping).where(
                LogicalEntityAssetMapping.logical_entity_id == entity.id
            )
        )
    mapping.status = "retired"
    world.db.flush()
    graph = read_business_linkage(world.db, world.requester, obj.id)
    assert graph.completeness.complete
    assert len(graph.nodes) == (1 if unmapped else 2)
    assert len(graph.edges) == (0 if unmapped else 1)
    assert graph.summary.physical_implementations == 0


@pytest.mark.parametrize("level", ["model", "entity", "attribute"])
def test_inaccessible_logical_intermediates_have_no_bypass(mapped, level):
    # Published ancestors gate nodes, their context and every physical implementation count.
    world, _, attr, model, entity, attribute, _, _, _, _ = mapped
    {"model": model, "entity": entity, "attribute": attribute}[level].status = "draft"
    world.db.flush()
    graph = read_business_linkage(world.db, world.requester, attr.id)
    assert len(graph.nodes) == 1
    assert graph.edges == []
    assert graph.summary.logical_concepts == graph.summary.physical_implementations == 0


@pytest.mark.parametrize("attribute_root", [True, False])
def test_wrong_semantic_levels_are_ignored(mapped, attribute_root):
    # Malformed assertions never turn a Column into an Entity implementation or vice versa.
    world, obj, attr, _, entity, attribute, table, column, _, _ = mapped
    world.db.add_all(
        [
            LogicalEntityAssetMapping(logical_entity_id=entity.id, asset_id=column.id),
            LogicalAttributeAssetMapping(
                logical_attribute_id=attribute.id, asset_id=table.id
            ),
            BusinessObjectLogicalEntityMapping(
                business_term_id=attr.id, logical_entity_id=entity.id
            ),
            BusinessAttributeLogicalAttributeMapping(
                business_term_id=obj.id, logical_attribute_id=attribute.id
            ),
        ]
    )
    world.db.flush()
    graph = read_business_linkage(
        world.db, world.requester, attr.id if attribute_root else obj.id
    )
    assert len(graph.nodes) == 3
    assert graph.summary.logical_concepts == graph.summary.physical_implementations == 1
    assert next(n.kind for n in graph.nodes if n.lane == "physical") == (
        "column" if attribute_root else "table"
    )


def test_legacy_mapping_and_other_business_concepts_never_expand(mapped):
    # Sharing explicit downstream nodes does not expand another business root or bypass logical mappings.
    world, obj, attr, _, entity, _, _, column, _, _ = mapped
    world.db.add(BusinessTermAssetMapping(business_term_id=obj.id, asset_id=column.id))
    world.db.add(
        BusinessObjectLogicalEntityMapping(
            business_term_id=attr.id, logical_entity_id=entity.id
        )
    )
    world.db.flush()
    graph = read_business_linkage(world.db, world.requester, obj.id)
    assert len([n for n in graph.nodes if n.lane == "business"]) == 1
    assert f"business:{attr.id}" not in {n.id for n in graph.nodes}
    assert f"asset:{column.id}" not in {n.id for n in graph.nodes}


def test_parent_database_schema_and_safe_source_context(mapped):
    # Containment and Source System identity explain physical location without exposing connection details.
    world, _, attr, _, _, _, table, column, _, _ = mapped
    db = world.db
    types = {item.code: item for item in db.scalars(select(AssetType))}
    database = Asset(name="Risk database", asset_type_id=types["database"].id)
    schema = Asset(name="mortgages", asset_type_id=types["schema"].id)
    source = SourceSystem(
        code="LINKAGE_SAFE",
        name="Lending platform",
        source_type="mysql",
        description="RESTRICTED_SOURCE_DESCRIPTION",
    )
    db.add_all([database, schema, source])
    db.flush()
    contains = db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    db.add_all(
        [
            AssetRelationship(
                source_asset_id=database.id,
                target_asset_id=schema.id,
                relationship_type_id=contains.id,
            ),
            AssetRelationship(
                source_asset_id=schema.id,
                target_asset_id=table.id,
                relationship_type_id=contains.id,
            ),
        ]
    )
    column.source_system_id = source.id
    column.metadata_json = {
        "native_type": "decimal(10,2)",
        "secret": "RESTRICTED_ASSET_METADATA",
    }
    column.description = "A" * 2000
    db.flush()
    db.expire_all()
    graph = read_business_linkage(db, world.requester, attr.id)
    physical = next(n for n in graph.nodes if n.lane == "physical")
    assert physical.database is not None
    assert physical.schema_context is not None
    assert physical.source_system is not None
    assert physical.definition is not None
    assert physical.database.id == database.id
    assert physical.schema_context.id == schema.id
    assert physical.source_system.id == source.id
    assert len(physical.definition) == 500
    assert "RESTRICTED" not in graph.model_dump_json()
    assert len(graph.nodes) == 3
    assert (
        graph.model_dump(mode="json", by_alias=True)["nodes"][2].get("schema")
        is not None
    )


def test_stable_order_ids_integrity_and_bounded_queries(mapped):
    # One bulk read per traversal stage serves converging paths without reading product memberships.
    world, obj, _, model, _, _, table, _, _, _ = mapped
    # Larger fan-out proves the read budget is independent of logical and physical object counts.
    entities = [
        LogicalEntity(
            name=f"Budget entity {index}",
            code=f"BUDGET_{index}",
            logical_data_model_id=model.id,
            status="published",
        )
        for index in range(12)
    ]
    implementations = [
        Asset(name=f"Budget table {index}", asset_type_id=table.asset_type_id)
        for index in range(12)
    ]
    world.db.add_all([*entities, *implementations])
    world.db.flush()
    for entity, asset in zip(entities, implementations, strict=True):
        world.db.add_all(
            [
                BusinessObjectLogicalEntityMapping(
                    business_term_id=obj.id, logical_entity_id=entity.id
                ),
                LogicalEntityAssetMapping(
                    logical_entity_id=entity.id, asset_id=table.id
                ),
                LogicalEntityAssetMapping(
                    logical_entity_id=entity.id, asset_id=asset.id
                ),
            ]
        )
    world.db.flush()
    statements = []

    def count(_connection, _cursor, statement, *_args):
        # Track the authorized graph read, excluding fixture creation and publication work.
        statements.append(statement)

    engine = world.db.get_bind()
    event.listen(engine, "before_cursor_execute", count)
    try:
        first = read_business_linkage(world.db, world.requester, obj.id)
    finally:
        event.remove(engine, "before_cursor_execute", count)
    second = read_business_linkage(world.db, world.requester, obj.id)
    assert first.model_dump() == second.model_dump()
    assert (
        first.summary.logical_concepts == first.summary.physical_implementations == 13
    )
    assert len(statements) <= 16
    assert not any(
        "data_product_asset" in statement or "data_product_use_case" in statement
        for statement in statements
    )
    assert first.summary.nodes == len({n.id for n in first.nodes})
    assert first.summary.edges == len({edge.id for edge in first.edges})


@pytest.mark.parametrize("limit", ["MAX_NODES", "MAX_EDGES", "MAX_ROWS"])
def test_limits_are_structured_errors_without_partial_graph(
    mapped, http, monkeypatch, limit
):
    # A limit is a failed complete traversal, never a successful response with silently missing nodes.
    monkeypatch.setattr(
        "app.business_terms.explorer." + limit, 0 if limit == "MAX_ROWS" else 1
    )
    response = http.get(f"/business-terms/{mapped[1].id}/linkage")
    assert response.status_code == 422
    assert set(response.json()) == {"detail"}
    assert response.json()["detail"]["code"] == "business_linkage_limit_exceeded"
    assert "nodes" not in response.json()


def test_unknown_unauthorized_and_unsupported_roots(mapped, http):
    # Missing/private roots have controlled 404 responses; generic Terms are not linkage starting points.
    from app.glossaries.model import Glossary

    world, obj, _, _, _, _, _, _, _, _ = mapped
    assert http.get("/business-terms/2147483647/linkage").status_code == 404
    collection = world.db.get(Glossary, obj.glossary_id)
    collection.status = "private"
    world.db.flush()
    app.dependency_overrides[get_current_user] = lambda: world.owner
    hidden = http.get(f"/business-terms/{obj.id}/linkage")
    assert hidden.status_code == 404
    assert obj.name not in hidden.text
    app.dependency_overrides[get_current_user] = lambda: world.requester
    obj.kind = "business_term"
    world.db.flush()
    assert http.get(f"/business-terms/{obj.id}/linkage").status_code == 422


def test_canonical_view_level_and_catalogue_visibility(mapped):
    # Published semantic assertions may implement a View; inactive source metadata remains catalogue-readable.
    world, obj, _, _, entity, _, _, _, _, _ = mapped
    view_type = world.db.scalar(select(AssetType).where(AssetType.code == "view"))
    source = SourceSystem(
        code="LINKAGE_INACTIVE",
        name="Inactive catalogue source",
        source_type="test",
        is_active=False,
    )
    world.db.add(source)
    world.db.flush()
    view = Asset(
        name="collateral_view",
        asset_type_id=view_type.id,
        source_system_id=source.id,
        status="archived",
    )
    world.db.add(view)
    world.db.flush()
    world.db.add(
        LogicalEntityAssetMapping(logical_entity_id=entity.id, asset_id=view.id)
    )
    world.db.flush()
    graph = read_business_linkage(world.db, world.owner, obj.id)
    node = next(
        node
        for node in graph.nodes
        if node.object_id == view.id and node.lane == "physical"
    )
    assert node.kind == "view"
    assert node.status == "archived"
    assert node.source_system is not None
    assert node.source_system.id == source.id


def test_context_reads_enforce_their_own_bulk_limit(mapped):
    # Dense parent metadata is bounded independently of semantic nodes and never becomes an unbounded scan.
    from app.assets.lineage_service import _resolve_hierarchy_contexts

    world, _, _, _, _, _, _, column, _, _ = mapped
    contains = world.db.scalar(
        select(AssetRelationshipType.id).where(AssetRelationshipType.code == "contains")
    )
    assert contains is not None
    with pytest.raises(HTTPException) as caught:
        _resolve_hierarchy_contexts(
            world.db,
            {column.id: column},
            contains,
            row_limit=0,
            extra_contexts=("database",),
        )
    assert caught.value.status_code == 422
    assert caught.value.detail == {"code": "graph_context_limit_exceeded", "limit": 0}


def test_query_failure_is_not_reported_as_an_authorized_empty_graph(
    mapped, http, monkeypatch
):
    # An unavailable catalogue must not be mistaken for an unmapped business concept.
    world, obj, _, _, _, _, _, _, _, _ = mapped

    def unavailable(*_args, **_kwargs):
        # Simulate a controlled shared-catalogue failure at a real traversal query boundary.
        raise HTTPException(503, "Catalogue temporarily unavailable")

    monkeypatch.setattr(world.db, "execute", unavailable)
    response = http.get(f"/business-terms/{obj.id}/linkage")
    assert response.status_code == 503
    assert response.json() == {"detail": "Catalogue temporarily unavailable"}


@pytest.mark.parametrize("index", [1, 2], ids=["business-object", "business-attribute"])
def test_direct_asset_mapping_api_requires_a_business_term(mapped, http, index):
    # Both write routes and the candidate picker reject concepts that use logical mappings.
    world, _, _, _, _, _, table, _, _, _ = mapped
    world.requester.role = "admin"
    term_id = mapped[index].id
    # Persist fixture data before the bulk route exercises its transaction rollback.
    world.db.commit()
    url = f"/business-terms/{term_id}"
    for response in (
        http.get(f"{url}/asset-mapping-picker"),
        http.post(f"{url}/asset-mappings", json={"asset_id": table.id}),
        http.post(f"{url}/asset-mapping-picker", json={"asset_ids": [table.id]}),
    ):
        assert response.status_code == 422, response.text
        assert response.json()["detail"].startswith("Only Business Terms")
    assert (
        world.db.scalar(
            select(BusinessTermAssetMapping).where(
                BusinessTermAssetMapping.business_term_id == term_id
            )
        )
        is None
    )
    linkage = http.get(f"{url}/linkage")
    assert linkage.status_code == 200, linkage.text
    assert {edge["relationship"] for edge in linkage.json()["edges"]} == {
        "represented_by",
        "implemented_by",
    }


def test_asset_mapping_picker_filters_before_paging_and_commits_atomically(
    mapped, http
):
    """The picker and write endpoints agree on domain, permissions and existing links."""
    world, obj, _, _, _, _, table, column, product, _ = mapped
    db = world.db
    world.requester.role = "admin"
    # Direct mapping is a Glossary Business Term workflow.
    term = BusinessTerm(
        name="Picker Address",
        definition="An address linked directly to an Asset.",
        glossary_id=obj.glossary_id,
        business_term_owner_id=world.requester.id,
    )
    db.add(term)
    source = SourceSystem(
        code="PICKER_LOCAL",
        name="Picker local",
        source_type="mysql",
        data_domain_id=product.domain_id,
    )
    foreign_domain = Domain(
        name="Picker outside domain",
        description="",
        functional_owner_id=world.requester.id,
    )
    db.add_all([source, foreign_domain])
    db.flush()
    # Use explicit domains to verify inherited and overridden catalogue scope.
    table.source_system_id = column.source_system_id = source.id
    table.data_domain_id = column.data_domain_id = product.domain_id
    table.name = "Picker address table"
    column.name = "Picker address column"
    unavailable = Asset(
        name="Picker address without source", asset_type_id=table.asset_type_id
    )
    foreign = Asset(
        name="Picker address in another domain",
        asset_type_id=table.asset_type_id,
        source_system_id=source.id,
        data_domain_id=foreign_domain.id,
    )
    archived = Asset(
        name="Picker address archived",
        asset_type_id=table.asset_type_id,
        source_system_id=source.id,
        data_domain_id=product.domain_id,
        status="archived",
    )
    db.add_all([unavailable, foreign, archived])
    db.flush()
    term_id, table_id, column_id, unavailable_id = (
        term.id,
        table.id,
        column.id,
        unavailable.id,
    )
    db.commit()
    url = f"/business-terms/{term_id}/asset-mapping-picker"
    page = http.get(url, params={"search": "PICKER ADDRESS", "limit": 1})
    assert page.status_code == 200, page.text
    assert [row["id"] for row in page.json()["items"]] == [column_id]
    assert page.json()["has_more"]
    filtered = http.get(
        url, params={"asset_type_id": table.asset_type_id, "search": "picker"}
    )
    assert [row["id"] for row in filtered.json()["items"]] == [table_id]
    assert (
        http.post(url, json={"asset_ids": [table_id, unavailable_id]}).status_code
        == 422
    )
    assert http.get(url, params={"linked": True}).json()["items"] == []
    response = http.post(url, json={"asset_ids": [table_id, column_id]})
    assert response.status_code == 201, response.text
    assert {row["asset_id"] for row in response.json()} == {table_id, column_id}
    assert http.get(url, params={"search": "picker"}).json()["items"] == []
    assert {
        row["id"] for row in http.get(url, params={"linked": True}).json()["items"]
    } == {table_id, column_id}

    # The overview read contract remains available to a Guest who cannot manage the mappings.
    world.requester.role = "guest"
    db.flush()
    page_url = f"/business-terms/{term_id}/linked-assets"
    page = http.get(page_url, params={"limit": 1})
    assert page.status_code == 200, page.text
    assert page.json()["total"] == 2
    assert page.json()["items"][0]["id"] == column_id
    assert page.json()["items"][0]["asset_type_code"] == "column"
    assert "can_remove" not in page.json()["items"][0]
    assert (
        http.get(page_url, params={"offset": 1, "limit": 1}).json()["items"][0]["id"]
        == table_id
    )
