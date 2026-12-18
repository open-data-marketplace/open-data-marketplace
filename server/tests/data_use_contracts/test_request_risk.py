"""Risk evaluates output exposure with the contract's classification rules."""

import json
from pathlib import Path

import pytest

from app.data_use_contracts.request_risk import calculate_request_risk
from app.data_use_contracts.revision_schemas import (
    AccessPolicyDocument,
    BundleBinding,
    TableBinding,
)

# The request page renders these same examples before the authoritative submission.
EXAMPLES = json.loads(
    (
        Path(__file__).resolve().parents[3]
        / "client/src/components/data_use_contract/requestRisk.examples.json"
    ).read_text(encoding="utf-8")
)


@pytest.mark.parametrize("example", EXAMPLES["cases"], ids=lambda case: case["name"])
def test_risk_follows_effective_output(example):
    # Validate fixture decisions against the same contracts used by real requests.
    level = calculate_request_risk(
        [TableBinding.model_validate(row) for row in EXAMPLES["bindings"]],
        AccessPolicyDocument.model_validate(example["policies"]),
        {4: example["product"]},
        [BundleBinding.model_validate(row) for row in EXAMPLES["bundles"]],
    )
    assert level == example["expected"]
