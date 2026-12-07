"""Verify physical ancestry on an isolated PostgreSQL catalogue, including scoped readers."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, select
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria

from app.assets.hierarchy import read_hierarchy
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.discovery.catalogue import PublicCatalogue
from app.discovery.router import asset as public_asset
from app.main import app
from app.source_systems.model import SourceSystem
from app.users.model import User


@pytest.fixture
def world(committed_catalogue: Engine) -> Iterator[tuple[Session, list[Asset], int]]:
    # Every scenario rolls back its own physical graph inside the fixture-owned migrated catalogue.
    with Session(committed_catalogue) as db:
        source = SourceSystem(
            code="hierarchy_test", name="Hierarchy test", source_type="manual"
        )
        db.add(source)
        db.flush()
        kinds = {kind.code: kind.id for kind in db.scalars(select(AssetType))}
        nodes = [
            Asset(
                asset_type_id=kinds[code],
                name=f"actual_{code}",
                source_system_id=source.id,
                origin="manual",
                # Deliberately misleading locators prove that names do not manufacture parents.
                external_qualified_name=f"wrong://invented/path/{code}",
            )
            for code in ["catalog", "schema", "view", "column"]
        ]
        db.add_all(nodes)
        db.flush()
        contains = db.scalars(
            select(AssetRelationshipType).where(
                AssetRelationshipType.code == "contains"
            )
        ).one()
        db.add_all(
            [
                AssetRelationship(
                    relationship_type_id=contains.id,
                    source_asset_id=parent.id,
                    target_asset_id=child.id,
                )
                for parent, child in zip(nodes, nodes[1:], strict=False)
            ]
        )
        db.flush()
        try:
            yield db, nodes, contains.id
        finally:
            db.rollback()


@pytest.mark.parametrize("index", range(4))
def test_ordered_paths_and_fixed_query_budget(world, index: int) -> None:
    # An entire ancestor chain costs one graph query plus one authorized Source System lookup.
    db, nodes, _ = world
    asset = nodes[index]
    _ = asset.asset_type
    statements = []

    def record(execution: ORMExecuteState) -> None:
        # Observe actual database reads rather than assuming the recursive query is depth-independent.
        if execution.is_select:
            statements.append(execution.statement)

    event.listen(db, "do_orm_execute", record)
    try:
        path = read_hierarchy(asset, db)
    finally:
        event.remove(db, "do_orm_execute", record)
    assert len(statements) == 2
    assert [node.type for node in path] == [
        "source_system",
        *[node.asset_type.code for node in nodes[: index + 1]],
    ]
    assert [node.id for node in path[1:]] == [node.id for node in nodes[: index + 1]]
    assert [node.name for node in path[1:]] == [
        node.name for node in nodes[: index + 1]
    ]
    assert [node.is_current for node in path] == [False] * (len(path) - 1) + [True]


def test_detail_endpoint_includes_hierarchy_without_relationship_previews(
    world,
) -> None:
    # The ordinary detail response is sufficient; browsers need no parent-by-parent requests.
    db, nodes, _ = world
    actor = User(id=999, username="reader", role="guest", is_disabled=False)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: actor
    try:
        response = TestClient(app).get(f"/assets/{nodes[-1].id}")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["relationships"] is None
        assert [node["id"] for node in body["hierarchy"][1:]] == [
            node.id for node in nodes
        ]
    finally:
        app.dependency_overrides.clear()


def test_hidden_ancestors_and_source_are_not_exposed_or_traversed(world) -> None:
    # Use the same ORM criteria mechanism as exact-domain agent sessions, including recursive aliases.
    db, nodes, _ = world
    hidden_id = nodes[1].id

    def restrict(execution: ORMExecuteState) -> None:
        # A hidden Schema must also prevent traversal to the otherwise readable Catalog above it.
        if execution.is_select:
            execution.statement = execution.statement.options(
                with_loader_criteria(
                    Asset, lambda entity: entity.id != hidden_id, include_aliases=True
                ),
                with_loader_criteria(
                    SourceSystem, lambda entity: entity.id < 0, include_aliases=True
                ),
            )

    event.listen(db, "do_orm_execute", restrict)
    try:
        path = read_hierarchy(nodes[-1], db)
    finally:
        event.remove(db, "do_orm_execute", restrict)
    assert [node.id for node in path] == [nodes[2].id, nodes[3].id]


def test_public_detail_includes_asset_ancestry_and_public_source_context(
    world,
) -> None:
    # Source identity is public overview context; no saved connector settings are part of its summary.
    db, nodes, _ = world
    detail = public_asset(nodes[-1].id, PublicCatalogue(db))
    assert [node.id for node in detail.hierarchy[1:]] == [node.id for node in nodes]
    assert detail.hierarchy[0].type == "source_system"
    assert detail.source_system_id == nodes[-1].source_system_id
    assert (
        detail.source_system is not None
        and detail.source_system.name == "Hierarchy test"
    )
    assert detail.external_qualified_name == nodes[-1].external_qualified_name


def test_missing_parents_inactive_edges_and_unsupported_kinds(world) -> None:
    # Inactive containment and unrelated technical types must not manufacture a path.
    db, nodes, contains_id = world
    contains = db.get(AssetRelationshipType, contains_id)
    assert contains is not None
    contains.is_active = False
    db.flush()
    assert [node.type for node in read_hierarchy(nodes[-1], db)] == [
        "source_system",
        "column",
    ]
    custom = AssetType(code="hierarchy_custom", name="Custom")
    db.add(custom)
    db.flush()
    unsupported = Asset(asset_type=custom, name="Unsupported", origin="manual")
    db.add(unsupported)
    db.flush()
    assert read_hierarchy(unsupported, db) == []


def test_ambiguous_and_cyclic_parents_stop_safely(world, caplog) -> None:
    # Invalid graph shapes preserve valid nearby nodes without picking an arbitrary parent.
    db, nodes, contains_id = world
    contains = db.get(AssetRelationshipType, contains_id)
    assert contains is not None
    contains.constraints.clear()
    extra = AssetRelationship(
        relationship_type_id=contains_id,
        source_asset_id=nodes[0].id,
        target_asset_id=nodes[-1].id,
    )
    db.add(extra)
    db.flush()
    assert [node.type for node in read_hierarchy(nodes[-1], db)] == [
        "source_system",
        "column",
    ]
    db.delete(extra)
    db.add(
        AssetRelationship(
            relationship_type_id=contains_id,
            source_asset_id=nodes[-1].id,
            target_asset_id=nodes[0].id,
        )
    )
    db.flush()
    assert len(read_hierarchy(nodes[-1], db)) == 5
    assert "ambiguous or cyclic parents" in caplog.text


@pytest.mark.parametrize(
    "codes",
    [
        ["system", "database", "table", "column"],
        ["database", "collection", "field"],
        ["schema", "volume", "directory", "directory", "file"],
    ],
)
def test_other_physical_paths_preserve_real_levels(world, codes: list[str]) -> None:
    # Relational, document and storage paths share containment, including repeated Directory levels.
    db, _, contains_id = world
    kinds = {kind.code: kind.id for kind in db.scalars(select(AssetType))}
    nodes = [
        Asset(asset_type_id=kinds[code], name=f"physical_{index}", origin="manual")
        for index, code in enumerate(codes)
    ]
    db.add_all(nodes)
    db.flush()
    db.add_all(
        [
            AssetRelationship(
                relationship_type_id=contains_id,
                source_asset_id=parent.id,
                target_asset_id=child.id,
            )
            for parent, child in zip(nodes, nodes[1:], strict=False)
        ]
    )
    db.flush()
    assert [node.type for node in read_hierarchy(nodes[-1], db)] == codes
