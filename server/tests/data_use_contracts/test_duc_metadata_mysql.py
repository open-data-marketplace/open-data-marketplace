"""Physical metadata budgets and validation parity on the isolated PostgreSQL catalogue."""

from collections.abc import Iterator
from contextlib import contextmanager
from math import ceil
from typing import cast
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetAttributeType, AssetAttributeValue
from app.data_use_contracts import generation, native_types
from app.data_use_contracts.policy_validation import build_snapshot
from app.data_use_contracts.semantic_validation import validate_marketplace_extension
from tests.data_use_contracts.test_data_use_contracts_mysql import World
from tests.data_use_contracts.test_data_use_contracts_mysql import world as world
from tests.data_use_contracts.test_duc_generation_mysql import pytestmark as pytestmark
from tests.duc_catalogue_fixtures import populate_products


def assert_metadata_error(error: HTTPException, code: str, column: Asset) -> None:
    # The Marketplace returns structured diagnostics with a stable catalogue path.
    assert error.status_code == 422
    detail = cast(object, error.detail)
    assert isinstance(detail, list) and len(detail) == 1
    assert isinstance(detail[0], dict)
    assert detail[0]["code"] == code
    assert detail[0]["path"] == f"assets/{column.id}"


@contextmanager
def metadata_budget(db: Session, attributes: int, locations: int = 0) -> Iterator[None]:
    # Exclude fixture setup, membership traversal and unrelated classification queries.
    connection = db.connection()
    statements: list[str] = []

    def record(
        _connection: object, _cursor: object, statement: str, *_args: object
    ) -> None:
        # Keep SQL shapes only, without catalogue values.
        statements.append(statement.lower())

    event.listen(connection, "before_cursor_execute", record)
    try:
        yield
    finally:
        event.remove(connection, "before_cursor_execute", record)
    assert sum("asset_attribute_value" in sql for sql in statements) == attributes
    assert (
        sum(
            "external_qualified_name =" in sql and "status in" in sql
            for sql in statements
        )
        == locations
    )


@pytest.mark.parametrize("representative", [False, True])
def test_contract_metadata_query_budget(
    world: World, monkeypatch: pytest.MonkeyPatch, representative: bool
) -> None:
    # Cross table and chunk boundaries without needing hundreds of membership lookups in CI.
    catalogue = populate_products(
        world.db, world.products, representative=representative
    )
    monkeypatch.setattr(native_types, "METADATA_BATCH_SIZE", 7)
    width = sum(map(len, catalogue.columns))
    reads = ceil(width / 7)
    with metadata_budget(world.db, reads):
        proposal = generation.generate_initial_document(world.db, world.contract)
    assert sum(len(binding.columns) for binding in proposal.bindings) == width
    with metadata_budget(world.db, reads, ceil((width + len(catalogue.tables)) / 7)):
        validate_marketplace_extension(world.db, world.contract, proposal, [])
    with metadata_budget(world.db, reads):
        build_snapshot(world.db, world.requester, proposal)


def test_location_conflicts_respect_inventory_visibility(world: World) -> None:
    # A hidden peer must not invalidate an otherwise unique physical identity.
    db = world.db
    column = populate_products(db, world.products).columns[0][0]
    proposal = generation.generate_initial_document(db, world.contract)
    peer = Asset(
        name="Previous column",
        asset_type=column.asset_type,
        source_system_id=column.source_system_id,
        external_id=uuid4().hex,
        external_qualified_name=column.external_qualified_name,
        status="deprecated",
    )
    db.add(peer)
    db.flush()
    # Initial discovery assigns eligibility on insert. Simulate a later policy exclusion.
    peer.scan_eligible = False
    db.flush()
    assert db.scalar(select(Asset.id).where(Asset.id == peer.id)) is None
    validate_marketplace_extension(db, world.contract, proposal, [])
    # A deprecated column still claims its path when returned to discovery.
    peer.scan_eligible = True
    db.flush()
    with pytest.raises(HTTPException) as error:
        validate_marketplace_extension(db, world.contract, proposal, [])
    assert_metadata_error(error.value, "PHYSICAL_AMBIGUITY", column)


def test_metadata_precedence_ambiguity_and_refresh(world: World) -> None:
    # Typed values override stale metadata until the connector stops supplying them.
    db = world.db
    column = populate_products(db, world.products).columns[0][0]
    original = generation.generate_initial_document(db, world.contract)
    column.metadata_json = {"data_type": "BOOLEAN", "nullable": True}
    db.flush()
    assert generation.generate_initial_document(db, world.contract) == original
    native = db.scalars(
        select(AssetAttributeValue)
        .join(
            AssetAttributeType,
            AssetAttributeType.id == AssetAttributeValue.attribute_type_id,
        )
        .where(
            AssetAttributeValue.asset_id == column.id,
            AssetAttributeType.code == "native_type",
        )
    ).one()
    # Even identical values in separate positions represent an ambiguous discovery.
    duplicate = AssetAttributeValue(
        asset_id=column.id,
        asset_type_id=column.asset_type_id,
        attribute_type_id=native.attribute_type_id,
        data_type=native.data_type,
        position=native.position + 1,
        value_text=native.value_text,
        value_string=native.value_string,
    )
    db.add(duplicate)
    db.flush()

    def expect_error(code: str) -> None:
        # Generation and subsequent document checks must identify the same failing column.
        for operation in (
            lambda: generation.generate_initial_document(db, world.contract),
            lambda: validate_marketplace_extension(db, world.contract, original, []),
        ):
            with pytest.raises(HTTPException) as error:
                operation()
            assert_metadata_error(error.value, code, column)

    expect_error("PROPERTY_METADATA")
    # The next operation must see fallback metadata, then its removal.
    db.delete(native)
    db.delete(duplicate)
    column.metadata_json = {"data_type": "BIGINT"}
    db.flush()
    assert generation.generate_initial_document(db, world.contract) == original
    validate_marketplace_extension(db, world.contract, original, [])
    column.metadata_json = {}
    db.flush()
    expect_error("PROPERTY_TYPE")
