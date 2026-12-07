"""Policy storage and fingerprints are deterministic without a database."""

import pytest
from pydantic import ValidationError

from app.data_use_contracts.policies import (
    AccessPolicies,
    Author,
    ColumnPolicy,
    RowFilter,
)
from app.data_use_contracts.revisions import canonical_hash, scope_hash


def policies() -> AccessPolicies:
    # Separate product scopes make unintended cross-owner fingerprint changes visible.
    return AccessPolicies.model_validate(
        {
            "shared_conditions": ["Delete after 30 days"],
            "products": [
                {
                    "data_product_id": identity,
                    "author": {"user_id": identity},
                    "reason": "Requested usage",
                }
                for identity in (1, 2)
            ],
        }
    )


def test_canonical_hash_and_product_scope_isolation() -> None:
    # Object insertion order is irrelevant; content changes and shared conditions remain significant.
    assert canonical_hash({"z": [1, "é"], "a": True}) == canonical_hash(
        {"a": True, "z": [1, "é"]}
    )
    value = policies()
    original = scope_hash(value, 1)
    value.products[1].conditions.append("Unrelated owner condition")
    assert scope_hash(value, 1) == original
    value.shared_conditions.append("No onward sharing")
    assert scope_hash(value, 1) != original
    with pytest.raises(ValueError):
        canonical_hash({"invalid": float("nan")})
    with pytest.raises(ValueError, match="no scope"):
        scope_hash(value, 99)


@pytest.mark.parametrize("identity", [{}, {"user_id": 1, "agent_id": 2}])
def test_author_identity_is_exclusive(identity: dict[str, int]) -> None:
    # An event must identify either the human or the stable external agent.
    with pytest.raises(ValidationError):
        Author.model_validate(identity)


def test_raw_sql_and_ambiguous_mask_actions_are_rejected() -> None:
    # Executable owner SQL is never a policy representation.
    with pytest.raises(ValidationError):
        ColumnPolicy.model_validate(
            {"column_asset_id": 1, "action": "mask", "sql": "SHA2(secret, 256)"}
        )
    with pytest.raises(ValidationError):
        RowFilter.model_validate(
            {
                "table_asset_id": 1,
                "where": "1=1",
                "reason": "Limit scope",
                "author": {"user_id": 1},
            }
        )


def test_predicates_validate_parameter_names_and_shapes() -> None:
    # Structured membership and null checks persist named values without executable text.
    data = {
        "table_asset_id": 1,
        "reason": "Regional access",
        "author": {"user_id": 1},
        "predicates": [
            {"column_asset_id": 2, "operator": "in", "parameter": "regions"}
        ],
        "parameters": {"regions": ["NL", "BE"]},
    }
    valid = RowFilter.model_validate(data)
    assert RowFilter.model_validate_json(valid.model_dump_json()) == valid
    for parameters in (
        {},
        {"regions": "NL"},
        {"regions": []},
        {"regions": ["NL"], "extra": 1},
    ):
        with pytest.raises(ValidationError):
            RowFilter.model_validate({**data, "parameters": parameters})


@pytest.mark.parametrize("change", ["projection", "mask", "filter", "local_condition"])
def test_product_fingerprint_covers_every_access_policy(change: str) -> None:
    # An owner's approval changes when any part of that product's approved access changes.
    value = AccessPolicies.model_validate(
        {
            "products": [
                {
                    "data_product_id": 1,
                    "author": {"user_id": 1},
                    "reason": "Reviewed scope",
                    "tables": [
                        {
                            "table_asset_id": 10,
                            "columns": [
                                {
                                    "column_asset_id": 11,
                                    "action": "mask",
                                    "mask": {
                                        "policy_id": "prefix",
                                        "version": "1",
                                        "parameters": {"length": 2},
                                        "scope": "Consumer",
                                        "reason": "Confidential",
                                    },
                                }
                            ],
                            "row_filters": [
                                {
                                    "table_asset_id": 10,
                                    "predicates": [
                                        {
                                            "column_asset_id": 11,
                                            "operator": "eq",
                                            "parameter": "region",
                                        }
                                    ],
                                    "parameters": {"region": "NL"},
                                    "author": {"user_id": 1},
                                    "reason": "Regional scope",
                                }
                            ],
                        }
                    ],
                }
            ]
        }
    )
    original = scope_hash(value, 1)
    table = value.products[0].tables[0]
    if change == "projection":
        table.columns.append(ColumnPolicy(column_asset_id=12, action="exclude"))
    elif change == "mask":
        assert table.columns[0].mask is not None
        table.columns[0].mask.version = "2"
    elif change == "filter":
        table.row_filters[0].parameters["region"] = "BE"
    else:
        value.products[0].conditions.append("No onward sharing")
    assert scope_hash(value, 1) != original
