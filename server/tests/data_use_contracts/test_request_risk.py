"""Risk evaluates output exposure with the contract's classification rules."""

import pytest

from app.data_use_contracts.request_risk import calculate_request_risk
from app.data_use_contracts.revision_schemas import AccessPolicyDocument, TableBinding


@pytest.mark.parametrize(
    (
        "column_code",
        "table_code",
        "product_code",
        "action",
        "mask",
        "excluded",
        "level",
    ),
    [
        ("INTERNAL", "INTERNAL", "INTERNAL", "include", None, False, "low"),
        (
            "UNCLASSIFIED",
            "UNCLASSIFIED",
            "UNCLASSIFIED",
            "include",
            None,
            False,
            "medium",
        ),
        ("UNCLASSIFIED", "CONFIDENTIAL", "INTERNAL", "include", None, False, "high"),
        (
            "UNCLASSIFIED",
            "UNCLASSIFIED",
            "HIGHLY_CONFIDENTIAL",
            "include",
            None,
            False,
            "high",
        ),
        ("CONFIDENTIAL", "INTERNAL", "INTERNAL", "mask", "redact", False, "low"),
        ("CONFIDENTIAL", "INTERNAL", "INTERNAL", "mask", "partial", False, "medium"),
        ("CONFIDENTIAL", "INTERNAL", "INTERNAL", "include", None, True, "low"),
        ("CONFIDENTIAL", "INTERNAL", "INTERNAL", "exclude", None, False, "low"),
    ],
)
def test_risk_follows_effective_output(
    column_code, table_code, product_code, action, mask, excluded, level
):
    # Keep one independent Internal output so excluding the sensitive table still leaves a request.
    bindings = [
        TableBinding.model_validate(
            {
                "data_product_id": 1,
                "table_asset_id": table,
                "odcs_object_id": f"table-{table}",
                "canonical_location": None,
                "classification_code": table_code if table == 2 else "INTERNAL",
                "columns": [
                    {
                        "column_asset_id": table + 10,
                        "odcs_property_id": f"column-{table}",
                        "canonical_location": None,
                        "classification_code": column_code
                        if table == 2
                        else "INTERNAL",
                    }
                ],
            }
        )
        for table in (2, 3)
    ]
    policy = AccessPolicyDocument.model_validate(
        {
            "target": "source_system",
            "tables": [
                {
                    "data_product_id": 1,
                    "table_asset_id": 2,
                    "action": "exclude",
                    "reason": "Not needed",
                }
            ]
            if excluded
            else [],
            "columns": [
                {
                    "data_product_id": 1,
                    "table_asset_id": table,
                    "column_asset_id": table + 10,
                    "action": action if table == 2 else "include",
                    "masking_policy_id": mask if table == 2 else None,
                    "masking_policy_version": "1" if mask and table == 2 else None,
                    "expected_output_type": "string" if mask and table == 2 else None,
                    "reason": "Reviewed exposure",
                }
                for table in (2, 3)
            ],
        }
    )
    assert calculate_request_risk(bindings, policy, {1: product_code}) == level
