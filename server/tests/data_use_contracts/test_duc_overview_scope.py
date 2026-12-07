"""Immutable scope summaries retain exclusion and masking semantics."""

from app.data_use_contracts.models import DataUseContractRevision
from app.data_use_contracts.overview import scope_summary


def test_projection_counts_and_historical_fallback() -> None:
    # A valid snapshot counts included and masked outputs, excluding a private column.
    columns = [
        {
            "data_product_id": 1,
            "table_asset_id": 10,
            "column_asset_id": index,
            "action": action,
            "reason": "Reviewed access",
            **(
                {"masking_policy_id": "redact", "masking_policy_version": "1"}
                if action == "mask"
                else {}
            ),
        }
        for index, action in enumerate(["include", "exclude", "mask"], start=11)
    ]
    revision = DataUseContractRevision(
        revision_number=4,
        request_context={
            "revision_request": {
                "validation": {"valid": True},
                "scope_snapshot": {
                    "bindings_complete": True,
                    "tables": [
                        {
                            "data_product_id": 1,
                            "table_asset_id": 10,
                            "odcs_object_id": "table10",
                            "canonical_location": None,
                            "classification_code": None,
                        }
                    ],
                    "policies": {"columns": columns},
                },
            }
        },
        addendums={"schema_version": 1, "products": []},
        odcs_document={},
    )
    result = scope_summary(revision)
    assert result is not None
    assert (
        result.table_count,
        result.projected_column_count,
        result.validation_status,
    ) == (1, 2, "valid")
    # Absent or malformed historical bindings must not invent a zero-sized approved output.
    assert scope_summary(None) is None
    revision.request_context = {}
    legacy = scope_summary(revision)
    assert legacy is not None and legacy.table_count is None
    revision.request_context = {
        "revision_request": {
            "validation": {"valid": False},
            "scope_snapshot": {"broken": True},
        }
    }
    invalid = scope_summary(revision)
    assert invalid is not None and invalid.table_count is None
    assert invalid.validation_status == "invalid"
