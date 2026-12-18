"""Contract scope must keep authority local while batching physical catalogue reads."""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import cast

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, event, select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.data_products.model import DataProductAsset
from app.data_use_contracts import generation, native_types
from app.data_use_contracts.policy_validation import build_snapshot
from app.data_use_contracts.requested_scope import requested_tables
from tests.data_use_contracts.test_data_use_contracts_mysql import World
from tests.data_use_contracts.test_data_use_contracts_mysql import world as world
from tests.data_use_contracts.test_duc_generation_mysql import pytestmark as pytestmark
from tests.duc_catalogue_fixtures import populate_products


@contextmanager
def scope_budget(
    db: Session, *, mappings: int, edges: int, total: int
) -> Iterator[None]:
    # Count actual statements on the current transaction, including any unexpected lazy loads.
    connection = db.connection()
    statements: list[str] = []

    def record(
        _connection: object, _cursor: object, statement: str, *_args: object
    ) -> None:
        # Keep SQL shapes only. The driver receives catalogue values separately.
        statements.append(" ".join(statement.lower().split()))

    event.listen(connection, "before_cursor_execute", record)
    try:
        yield
    finally:
        event.remove(connection, "before_cursor_execute", record)
    assert 0 < sum("from data_product_asset " in s for s in statements) <= mappings
    assert 0 < sum("from asset_relationship " in s for s in statements) <= edges
    assert len(statements) <= total


@pytest.mark.parametrize("wide", [False, True])
def test_generation_and_snapshot_scope_budget(
    world: World, monkeypatch: pytest.MonkeyPatch, wide: bool
) -> None:
    # Two small tables or five tables/views across both connectors. Force multiple chunks per wide table.
    db = world.db
    catalogue = populate_products(db, world.products, representative=wide)
    monkeypatch.setattr(native_types, "METADATA_BATCH_SIZE", 7)
    # Allow one mapping and one parent read per frontier chunk, plus downward table discovery.
    with scope_budget(
        db,
        mappings=16 if wide else 5,
        edges=31 if wide else 8,
        total=80 if wide else 27,
    ):
        proposal = generation.generate_initial_document(db, world.contract)
    assert sum(len(t.columns) for t in proposal.bindings) == sum(
        map(len, catalogue.columns)
    )
    # Persistence must recheck the catalogue independently, including direct view column mappings.
    with scope_budget(
        db,
        mappings=10 if wide else 2,
        edges=25 if wide else 6,
        total=70 if wide else 25,
    ):
        build_snapshot(db, world.requester, proposal)


def assert_scope_error(world: World, asset: Asset, code: str) -> None:
    # A rejected projection must still identify the offending catalogue record.
    with pytest.raises(HTTPException) as error:
        requested_tables(world.db, {world.products[0].id})
    assert error.value.status_code == 422
    detail = cast(object, error.value.detail)
    assert isinstance(detail, list) and isinstance(detail[0], dict)
    assert detail[0]["code"] == code
    assert detail[0]["path"] == f"assets/{asset.id}"


@pytest.mark.parametrize("nested", [False, True])
def test_column_only_projection_cannot_borrow_another_products_table(
    world: World,
    nested: bool,
) -> None:
    # A single mapped column authorizes only itself while the parent is unassigned.
    db = world.db
    catalogue = populate_products(db, world.products)
    table, column = catalogue.tables[0], catalogue.columns[0][0]
    product, other = world.products
    if nested:
        # A field nested under a sibling column still needs the same physical table.
        edge = db.scalars(
            select(AssetRelationship).where(
                AssetRelationship.source_asset_id == table.id,
                AssetRelationship.target_asset_id == column.id,
            )
        ).one()
        edge.source_asset_id = catalogue.columns[0][1].id
    db.execute(delete(DataProductAsset).where(DataProductAsset.asset_id == table.id))
    db.add(DataProductAsset(data_product_id=product.id, asset_id=column.id))
    db.flush()
    scope = requested_tables(db, {product.id})
    assert [t.columns for t in scope] == [(column,)]
    # A later namespace claim by another family invalidates the previously valid projection.
    db.add(
        DataProductAsset(data_product_id=other.id, asset_id=catalogue.namespaces[0].id)
    )
    db.flush()
    assert_scope_error(world, table, "PRODUCT_MEMBERSHIP")


def test_unrelated_family_mapping_on_column_denies_whole_table(world: World) -> None:
    # Membership on the parent cannot override conflicting accountability on one child.
    db = world.db
    catalogue = populate_products(db, world.products)
    column = catalogue.columns[0][0]
    proposal = generation.generate_initial_document(db, world.contract)
    db.add(DataProductAsset(data_product_id=world.products[1].id, asset_id=column.id))
    db.flush()
    assert_scope_error(world, column, "PRODUCT_MEMBERSHIP")
    with pytest.raises(HTTPException) as error:
        build_snapshot(db, world.requester, proposal)
    assert error.value.status_code == 422
    detail = cast(object, error.value.detail)
    assert isinstance(detail, list) and detail[0]["code"] == "COLUMN_MEMBERSHIP"


def test_second_parent_respects_visibility_and_ambiguity(world: World) -> None:
    # A retired or excluded table must not claim columns from the visible inventory.
    db = world.db
    catalogue = populate_products(db, world.products)
    column, peer = catalogue.columns[0][0], catalogue.tables[1]
    contains = db.scalars(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    ).one()
    db.add(
        AssetRelationship(
            source_asset_id=peer.id,
            target_asset_id=column.id,
            relationship_type_id=contains.id,
        )
    )
    peer.scan_eligible = False
    db.flush()
    tables = requested_tables(db, {world.products[0].id})
    assert tables[0].columns == tuple(catalogue.columns[0])
    # Once visible, both paths must be considered even though only one Product was requested.
    peer.scan_eligible = True
    db.flush()
    assert_scope_error(world, column, "COLUMN_MEMBERSHIP")


def test_cyclic_containment_is_rejected(world: World) -> None:
    # Ancestor loading must terminate while the physical scope still rejects the cycle.
    db = world.db
    catalogue = populate_products(db, world.products)
    column = catalogue.columns[0][0]
    contains = db.scalars(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    ).one()
    db.add(
        AssetRelationship(
            source_asset_id=column.id,
            target_asset_id=column.id,
            relationship_type_id=contains.id,
        )
    )
    db.flush()
    assert_scope_error(world, column, "ASSET_HIERARCHY")
