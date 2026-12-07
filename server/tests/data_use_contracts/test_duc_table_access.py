"""Table decisions preserve legacy policy interpretation and explicit access precedence."""

import pytest
from pydantic import ValidationError

from app.data_use_contracts.odcs_extension import effective_access
from app.data_use_contracts.owner_workflow import fingerprint
from app.data_use_contracts.policies import Author
from app.data_use_contracts.revision_diff import compare_scopes
from app.data_use_contracts.revision_schemas import (
    AccessPolicyDocument,
    TableAccessDecision,
)
from tests.data_use_contracts.test_duc_owner_contracts import scope


def test_legacy_include_and_explicit_include_have_identical_access() -> None:
    # Defaults must not invalidate an existing owner's signed scope.
    before = scope()
    after = before.model_copy(deep=True)
    after.policies.tables = [
        TableAccessDecision(
            data_product_id=1,
            table_asset_id=2,
            action="include",
            reason="Requested table",
        )
    ]
    assert "tables" not in before.policies.model_dump(mode="json")
    assert fingerprint(before, 1) == fingerprint(after, 1)
    assert effective_access(before.policies) == effective_access(after.policies)
    assert not compare_scopes(before, after, Author(user_id=1), "Review")[0]
    after.policies.tables[0].action = "exclude"
    assert fingerprint(before, 1) != fingerprint(after, 1)
    assert fingerprint(before, 4) == fingerprint(after, 4)
    assert [t.data_product_id for t in effective_access(after.policies)] == [4]
    assert after.policies.columns == before.policies.columns
    after.policies.tables[0].action = "include"
    assert effective_access(before.policies) == effective_access(after.policies)


@pytest.mark.parametrize(
    "tables",
    [
        [
            {
                "data_product_id": 1,
                "table_asset_id": 2,
                "action": "mask",
                "reason": "Invalid table mask",
            }
        ],
        [
            {
                "data_product_id": 1,
                "table_asset_id": 2,
                "action": "exclude",
                "reason": "First",
            },
            {
                "data_product_id": 1,
                "table_asset_id": 2,
                "action": "include",
                "reason": "Conflicting",
            },
        ],
    ],
)
def test_invalid_or_duplicate_table_decisions_are_rejected(
    tables: list[dict[str, object]],
) -> None:
    # One stable table can have exactly one Include or Exclude decision in a snapshot.
    with pytest.raises(ValidationError):
        AccessPolicyDocument.model_validate({"tables": tables})
