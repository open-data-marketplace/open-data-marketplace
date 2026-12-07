import pytest
from fastapi import HTTPException

from app.assets.default_metamodel import DATA_FLOW_CODE
from app.assets.model import (
    Asset,
    AssetRelationshipType,
    AssetRelationshipTypeConstraint,
)
from app.assets.relationship_service import validate_relationship


def asset(identifier: int, asset_type_id: int) -> Asset:
    return Asset(id=identifier, asset_type_id=asset_type_id, name=f"a{identifier}")


def relationship_type(
    pairs: tuple[tuple[int, int], ...] = (), **values
) -> AssetRelationshipType:
    return AssetRelationshipType(
        **{"id": 1, "code": "contains", "allow_self": False, **values},
        constraints=[
            AssetRelationshipTypeConstraint(
                source_asset_type_id=source, target_asset_type_id=target
            )
            for source, target in pairs
        ],
    )


def test_unconstrained_type_accepts_any_pair() -> None:
    validate_relationship(relationship_type(), asset(1, 10), asset(2, 20))


MULTI_PAIRS = ((1, 2), (2, 4), (3, 4))


@pytest.mark.parametrize(("source_type", "target_type"), MULTI_PAIRS)
def test_one_type_allows_each_of_its_pairs(source_type, target_type) -> None:
    rel_type = relationship_type(MULTI_PAIRS)
    validate_relationship(rel_type, asset(1, source_type), asset(2, target_type))


@pytest.mark.parametrize(
    ("source_type", "target_type"),
    [(1, 4), (2, 1), (4, 2), (3, 2)],
)
def test_pairs_outside_the_constraints_are_rejected(source_type, target_type) -> None:
    rel_type = relationship_type(MULTI_PAIRS)
    with pytest.raises(HTTPException) as error:
        validate_relationship(rel_type, asset(1, source_type), asset(2, target_type))
    assert error.value.status_code == 422
    assert "combination is not allowed" in error.value.detail


def test_self_relationship_requires_explicit_permission() -> None:
    node = asset(1, 1)
    with pytest.raises(HTTPException) as error:
        validate_relationship(relationship_type(), node, node)
    assert error.value.status_code == 422
    validate_relationship(relationship_type(allow_self=True), node, node)


def test_self_relationship_still_checked_against_constraints() -> None:
    node = asset(1, 1)
    rel_type = relationship_type(((1, 1),), allow_self=True)
    validate_relationship(rel_type, node, node)
    with pytest.raises(HTTPException):
        validate_relationship(relationship_type(((1, 2),), allow_self=True), node, node)


def test_same_asset_type_does_not_mean_self_relationship() -> None:
    validate_relationship(relationship_type(((1, 1),)), asset(1, 1), asset(2, 1))


@pytest.mark.parametrize("asset_type_id", [5, 7])
def test_data_flow_allows_same_type_table_and_column_edges(asset_type_id) -> None:
    flow = relationship_type(
        ((5, 5), (7, 7)),
        code=DATA_FLOW_CODE,
        allow_self=False,
    )
    validate_relationship(flow, asset(1, asset_type_id), asset(2, asset_type_id))


@pytest.mark.parametrize(
    ("source_type", "target_type"),
    [(5, 7), (7, 5), (3, 5), (1, 3)],
)
def test_data_flow_rejects_unsupported_asset_type_pairs(source_type, target_type):
    flow = relationship_type(
        ((5, 5), (7, 7)),
        code=DATA_FLOW_CODE,
        allow_self=False,
    )
    with pytest.raises(HTTPException) as error:
        validate_relationship(flow, asset(1, source_type), asset(2, target_type))
    assert error.value.status_code == 422
