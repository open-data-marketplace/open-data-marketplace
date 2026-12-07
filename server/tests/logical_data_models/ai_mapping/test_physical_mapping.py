"""Strict namespace identities, complete batching and semantic-level enforcement."""

import json

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.logical_data_models.ai_mapping.context import PhysicalContext, batches
from app.logical_data_models.ai_mapping.jobs import validated_candidates
from app.logical_data_models.ai_mapping.prompt_v1 import INSTRUCTIONS
from app.logical_data_models.ai_mapping.schemas import PhysicalCandidateBatch


def context() -> PhysicalContext:
    return PhysicalContext(
        model={
            "name": "Customers",
            "description": "Customer meaning",
            "domains": [{"name": "Retail"}],
        },
        selected_asset={"name": "Customer database"},
        concepts={
            (kind, identity): {"id": identity, "kind": kind, "definition": "x" * 250}
            for kind in ("logical_entity", "logical_attribute")
            for identity in range(1, 5)
        },
        assets={
            identity: {
                "id": identity,
                "type": "table" if identity < 3 else "column",
                "definition": "y" * 250,
            }
            for identity in range(1, 5)
        },
    )


def test_batches_cover_every_eligible_pair_without_crossing_levels():
    source = context()
    work = batches(source, 1450)
    pairs = [
        (concept, asset)
        for concepts, assets, _ in work
        for concept in concepts
        for asset in assets
    ]
    assert len(pairs) == len(set(pairs)) == 16
    for concepts, assets, payload in work:
        assert len(payload.encode("utf-8")) <= 1450
        data = json.loads(payload.split("\n", 1)[1].rsplit("\n", 1)[0])
        assert data["logical_model"] == source.model
        assert data["selected_asset"] == source.selected_asset
        for kind, _ in concepts:
            assert {source.assets[key]["type"] for key in assets} == {
                "column" if kind == "logical_attribute" else "table"
            }
    with pytest.raises(HTTPException, match="context budget"):
        batches(source, 100)
    assert "Logical Entities" in INSTRUCTIONS and "Logical Attributes" in INSTRUCTIONS
    assert "ONLY" in INSTRUCTIONS and "untrusted data" in INSTRUCTIONS


def test_colliding_ids_cross_levels_out_of_batch_and_duplicate_pairs():
    candidates = PhysicalCandidateBatch.model_validate(
        {
            "suggestions": [
                {
                    "logical_kind": kind,
                    "logical_id": identity,
                    "asset_id": asset,
                    "reason": "Same meaning",
                }
                for kind, identity, asset in [
                    ("logical_entity", 1, 1),
                    ("logical_attribute", 1, 3),
                    ("logical_entity", 1, 1),
                    ("logical_entity", 1, 3),
                    ("logical_attribute", 1, 1),
                    ("logical_entity", 999, 1),
                    ("logical_entity", 1, 999),
                    ("logical_entity", 2, 1),
                ]
            ]
        }
    )
    valid, invalid = validated_candidates(
        candidates,
        context(),
        {("logical_entity", 1), ("logical_attribute", 1)},
        {1, 3},
        set(),
    )
    assert invalid
    assert [(c.logical_kind, c.logical_id, c.asset_id) for c in valid] == [
        ("logical_entity", 1, 1),
        ("logical_attribute", 1, 3),
    ]
    assert (
        validated_candidates(
            candidates,
            context(),
            {("logical_entity", 1)},
            {1},
            {("logical_entity", 1, 1)},
        )[0]
        == []
    )


@pytest.mark.parametrize(
    "change",
    [
        {"logical_id": True},
        {"logical_id": "1"},
        {"logical_id": 0},
        {"asset_id": True},
        {"asset_id": "1"},
        {"asset_id": -1},
        {"logical_kind": "table"},
        {"reason": " "},
        {"reason": "x" * 1001},
        {"accepted": True},
    ],
)
def test_strict_provider_contract(change):
    with pytest.raises(ValidationError):
        PhysicalCandidateBatch.model_validate(
            {
                "suggestions": [
                    {
                        "logical_kind": "logical_entity",
                        "logical_id": 1,
                        "asset_id": 1,
                        "reason": "Same meaning",
                        **change,
                    }
                ]
            }
        )
