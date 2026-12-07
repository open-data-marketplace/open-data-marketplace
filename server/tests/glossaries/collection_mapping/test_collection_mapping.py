"""Strict provider identities and complete, level-preserving context batches."""

import json

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.glossaries.collection_mapping.context import CollectionContext, batches
from app.glossaries.collection_mapping.jobs import validated_candidates
from app.glossaries.collection_mapping.prompt_v1 import INSTRUCTIONS
from app.glossaries.collection_mapping.schemas import LogicalCandidateBatch


def context() -> CollectionContext:
    return CollectionContext(
        collection={
            "name": "Customers",
            "description": "Business meaning",
            "domains": [{"name": "Retail"}],
        },
        model={"id": 9, "name": "Customer model"},
        terms={
            1: {
                "id": 1,
                "name": "Customer",
                "kind": "business_object",
                "definition": "x" * 250,
            },
            2: {
                "id": 2,
                "name": "Name",
                "kind": "business_attribute",
                "definition": "y" * 250,
            },
        },
        concepts={
            (kind, identifier): {
                "id": identifier,
                "kind": kind,
                "definition": "z" * 250,
            }
            for kind in ("logical_entity", "logical_attribute")
            for identifier in range(1, 5)
        },
    )


def test_batches_cover_both_levels_without_cross_level_pairs():
    source = context()
    work = batches(source, 1350)
    pairs = [
        (term, target)
        for terms, targets, _ in work
        for term in terms
        for target in targets
    ]
    assert len(pairs) == len(set(pairs)) == 8
    for terms, targets, payload in work:
        assert len(payload.encode()) <= 1350
        data = json.loads(payload.split("\n", 1)[1].rsplit("\n", 1)[0])
        assert data["collection"] == source.collection
        assert data["logical_model"] == source.model
        for term in terms:
            assert {target[0] for target in targets} == {
                "logical_entity"
                if source.terms[term]["kind"] == "business_object"
                else "logical_attribute"
            }
    assert "Business Objects" in INSTRUCTIONS and "Business Attributes" in INSTRUCTIONS
    assert "untrusted data" in INSTRUCTIONS
    with pytest.raises(HTTPException, match="context budget"):
        batches(source, 100)


def test_candidate_ids_kinds_scope_and_duplicates_are_validated():
    result = LogicalCandidateBatch.model_validate(
        {
            "suggestions": [
                {
                    "business_term_id": term,
                    "logical_kind": kind,
                    "logical_id": target,
                    "reason": "Matching meaning",
                }
                for term, kind, target in [
                    (1, "logical_entity", 1),
                    (1, "logical_entity", 1),
                    (1, "logical_attribute", 1),
                    (2, "logical_entity", 1),
                    (999, "logical_entity", 1),
                    (1, "logical_entity", 999),
                    (1, "logical_entity", 2),
                ]
            ]
        }
    )
    valid, invalid = validated_candidates(
        result,
        context(),
        {1, 2},
        {("logical_entity", 1), ("logical_attribute", 1)},
        set(),
    )
    assert invalid
    assert [
        (row.business_term_id, row.logical_kind, row.logical_id) for row in valid
    ] == [(1, "logical_entity", 1)]
    assert (
        validated_candidates(
            result, context(), {1}, {("logical_entity", 1)}, {(1, "logical_entity", 1)}
        )[0]
        == []
    )


@pytest.mark.parametrize(
    "change",
    [
        {"logical_id": True},
        {"logical_id": "1"},
        {"logical_id": -1},
        {"logical_kind": "table"},
        {"reason": " "},
        {"reason": "x" * 1001},
        {"accepted": True},
    ],
)
def test_provider_schema_rejects_malformed_candidates(change):
    with pytest.raises(ValidationError):
        LogicalCandidateBatch.model_validate(
            {
                "suggestions": [
                    {
                        "business_term_id": 1,
                        "logical_kind": "logical_entity",
                        "logical_id": 1,
                        "reason": "Matching meaning",
                        **change,
                    }
                ]
            }
        )
