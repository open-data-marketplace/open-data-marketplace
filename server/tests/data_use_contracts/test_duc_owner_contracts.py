"""Pure policy contracts and Product-only approval fingerprints."""

import pytest
from pydantic import ValidationError

from app.data_use_contracts.filter_predicates import FilterComparison
from app.data_use_contracts.owner_workflow import OwnerAddendumRequest, fingerprint
from app.data_use_contracts.revision_schemas import (
    AccessPolicyDocument,
    ColumnPolicy,
    ScopeSnapshot,
)


def scope() -> ScopeSnapshot:
    # Fingerprint tests isolate operational policies from unrelated Products and audit explanations.
    return ScopeSnapshot(
        bindings_complete=True,
        policies=AccessPolicyDocument(
            columns=[
                ColumnPolicy(
                    data_product_id=1,
                    table_asset_id=2,
                    column_asset_id=3,
                    action="mask",
                    masking_policy_id="reviewed",
                    masking_policy_version="1",
                    expected_output_type="string",
                    parameters={"reason": "operational parameter"},
                    reason="Owner explanation",
                ),
                ColumnPolicy(
                    data_product_id=4,
                    table_asset_id=5,
                    column_asset_id=6,
                    action="include",
                    reason="Other owner",
                ),
            ]
        ),
    )


def test_fingerprint_excludes_other_product_and_explanations() -> None:
    # An independent owner or a more readable explanation cannot revoke another owner's unchanged approval.
    before = scope()
    after = before.model_copy(deep=True)
    after.policies.columns[1].action = "exclude"
    after.policies.columns[0].reason = "A clearer explanation"
    assert fingerprint(before, 1) == fingerprint(after, 1)
    assert fingerprint(before, 4) != fingerprint(after, 4)
    after.policies.columns.reverse()
    assert fingerprint(before, 1) == fingerprint(after, 1)


def test_fingerprint_preserves_all_operational_parameters_and_shared_obligations() -> (
    None
):
    # Parameter keys named like audit fields remain significant; only the actual policy explanation is excluded.
    before = scope()
    after = before.model_copy(deep=True)
    after.policies.columns[0].parameters["reason"] = "different operational parameter"
    assert fingerprint(before, 1) != fingerprint(after, 1)
    after = before.model_copy(deep=True)
    after.policies.shared_conditions = ["Retention: 30 days"]
    assert fingerprint(before, 1) != fingerprint(after, 1)
    assert fingerprint(before, 4) != fingerprint(after, 4)


@pytest.mark.parametrize(
    "operator",
    [
        "eq; DROP TABLE users",
        "sql",
        "exists",
        "select",
        "join",
        "function",
        "--",
        "eq /* bypass */",
    ],
)
def test_sql_fragments_are_not_predicate_operators(operator: str) -> None:
    # Only approved relational operations can become structured row restrictions.
    with pytest.raises(ValidationError):
        FilterComparison.model_validate(
            {"op": operator, "column_asset_id": 3, "parameter": "value"}
        )


def test_whitespace_reason_and_untrusted_sql_fields_are_rejected() -> None:
    # A commit must explain its business purpose and cannot carry an alternate executable representation.
    with pytest.raises(ValidationError):
        OwnerAddendumRequest.model_validate(
            {
                "expected_revision_id": 1,
                "idempotency_key": "25a0525d-5dfd-43ee-a2a9-eec26b8c8256",
                "reason": "   ",
                "policies": scope().policies.model_dump(mode="json"),
            }
        )
    with pytest.raises(ValidationError):
        FilterComparison.model_validate(
            {
                "op": "eq",
                "column_asset_id": 3,
                "parameter": "value",
                "sql": "country = 'NL' OR 1=1",
            }
        )


def test_fingerprint_ignores_server_labels_but_preserves_shared_access_terms() -> None:
    # Another owner's approval/version event cannot revoke an unchanged projection.
    before = scope()
    before.document_properties = {
        "version": "1",
        "status": "proposed",
        "description": {"usage": "Analytics"},
    }
    after = before.model_copy(deep=True)
    after.document_properties.update(version="9", status="active")
    assert fingerprint(before, 1) == fingerprint(after, 1)
    after.document_properties["description"] = {"usage": "Different use"}
    assert fingerprint(before, 1) != fingerprint(after, 1)
