"""Table access decisions retain column intent and constrain immutable effective access."""

from uuid import uuid4

import pytest
import yaml
from fastapi import HTTPException

from app.data_use_contracts.odcs_extension import (
    SCOPE_PROPERTY,
    ContractScope,
    custom_value,
    effective_access,
)
from app.data_use_contracts.overview import scope_summary
from app.data_use_contracts.owner_workflow import OwnerAddendumRequest
from app.data_use_contracts.policies import AccessPolicies
from app.data_use_contracts.revision_diff import snapshot, stored_policy_document
from app.data_use_contracts.revision_schemas import (
    PolicyValidationRequest,
    TableAccessDecision,
)
from tests.data_use_contracts.test_data_use_contracts_mysql import (
    pytestmark as pytestmark,
)
from tests.data_use_contracts.test_data_use_contracts_mysql import world as world
from tests.data_use_contracts.test_duc_generation_mysql import GeneratedWorld
from tests.data_use_contracts.test_duc_generation_mysql import (
    generated_world as generated_world,
)
from tests.data_use_contracts.test_duc_owner_workflow_mysql import (
    current_id,
    decide,
    submit,
    workflow,
)


def test_table_exclusion_round_trip_preserves_columns_and_final_odcs(
    generated_world: GeneratedWorld,
) -> None:
    # Table precedence survives save/reload and final approval without overwriting original or column intent.
    g, w = generated_world, generated_world.world
    contract = submit(g)
    flow = workflow(g)
    original = flow.revision(contract.id, current_id(contract))
    original_json = original.odcs_document.copy()
    policies = snapshot(original).policies.model_copy(deep=True)
    table = next(
        t for t in snapshot(original).tables if t.data_product_id == w.products[0].id
    )
    masked = next(
        c
        for c in policies.columns
        if c.data_product_id == w.products[0].id
        and c.table_asset_id == table.table_asset_id
        and c.column_asset_id == g.catalogue.columns[0][1].id
    )
    masked.action = "mask"
    masked.masking_policy_id, masked.masking_policy_version = "redact", "1"
    masked.parameters, masked.expected_output_type = (
        {"replacement": "[REDACTED]"},
        "string",
    )
    policies.tables = [
        TableAccessDecision(
            data_product_id=w.products[0].id,
            table_asset_id=table.table_asset_id,
            action="exclude",
            reason="No access to this table",
        )
    ]
    assert flow.validate_policy(
        contract.id,
        PolicyValidationRequest(expected_revision_id=original.id, policies=policies),
    ).valid
    saved = flow.addendum(
        contract.id,
        w.products[0].id,
        OwnerAddendumRequest(
            expected_revision_id=original.id,
            idempotency_key=uuid4(),
            policies=policies,
            reason="Restrict table access",
        ),
    )
    assert saved.policies is not None and saved.policies.tables == policies.tables
    assert saved.policies.columns == policies.columns
    assert saved.odcs_document is not None and saved.odcs_yaml is not None
    scope = ContractScope.model_validate(
        custom_value(saved.odcs_document, SCOPE_PROPERTY)
    )
    assert all(
        t.table_asset_id != table.table_asset_id for t in scope.effective_access or []
    )
    assert saved.odcs_document["schema"] == original_json["schema"]
    assert yaml.safe_load(saved.odcs_yaml) == saved.odcs_document
    assert (
        saved.product_changes[0].tables[0].changes[0].change_type
        == "table_access_changed"
    )
    persisted = flow.revision(contract.id, saved.id)
    summary = scope_summary(persisted)
    assert summary is not None
    assert summary.table_count == len(snapshot(original).tables) - 1
    assert (
        stored_policy_document(
            AccessPolicies.model_validate(persisted.addendums)
        ).tables
        == policies.tables
    )
    assert flow.runtime.validator is not None
    assert not flow.runtime.validator.validate(saved.odcs_document, "v3.2.0")
    # A stale confirmation cannot approve a table decision it never reviewed.
    with pytest.raises(HTTPException) as stale:
        flow.decision(
            contract.id,
            w.products[0].id,
            expected_revision_id=original.id,
            expected_scope_hash="a" * 64,
            key=uuid4(),
            decision="approved",
            reason="Stale review",
        )
    assert stale.value.status_code == 409
    policies.tables[0].action = "include"
    restored = flow.addendum(
        contract.id,
        w.products[0].id,
        OwnerAddendumRequest(
            expected_revision_id=saved.id,
            idempotency_key=uuid4(),
            policies=policies,
            reason="Restore requested table",
        ),
    )
    assert (
        restored.policies is not None and restored.policies.columns == policies.columns
    )
    assert any(
        t.table_asset_id == table.table_asset_id
        for t in effective_access(restored.policies)
    )
    assert restored.odcs_document is not None
    assert not flow.runtime.validator.validate(restored.odcs_document, "v3.2.0")
    # Final formal YAML uses the same allowlist after the table is excluded again.
    policies.tables[0].action = "exclude"
    flow.addendum(
        contract.id,
        w.products[0].id,
        OwnerAddendumRequest(
            expected_revision_id=restored.id,
            idempotency_key=uuid4(),
            policies=policies,
            reason="Final minimum access",
        ),
    )
    decide(g, contract, w.owner, w.products[0].id)
    decide(g, contract, g.owner_two, w.products[1].id)
    final = flow.pointer(contract.id, True, True)
    assert final.odcs_document is not None and final.odcs_yaml is not None
    exported = yaml.safe_load(final.odcs_yaml)
    final_scope = ContractScope.model_validate(custom_value(exported, SCOPE_PROPERTY))
    assert all(
        t.table_asset_id != table.table_asset_id
        for t in final_scope.effective_access or []
    )
    assert not flow.runtime.validator.validate(exported, "v3.2.0")
    w.db.expire(original)
    assert original.odcs_document == original_json


@pytest.mark.parametrize(
    "problem", ["foreign_owner", "unknown_table", "outside_contract"]
)
def test_table_references_respect_request_and_owner_scope(
    generated_world: GeneratedWorld, problem: str
) -> None:
    # A real table's existence grants neither ownership nor inclusion in this consumer request.
    g, w = generated_world, generated_world.world
    contract = submit(g)
    flow = workflow(g)
    original = flow.pointer(contract.id, False, True)
    assert original.policies is not None and original.bindings is not None
    table = next(
        t
        for t in original.bindings
        if t.data_product_id == w.products[1 if problem == "foreign_owner" else 0].id
    )
    policies = original.policies.model_copy(deep=True)
    policies.tables = [
        TableAccessDecision(
            data_product_id=999999
            if problem == "outside_contract"
            else table.data_product_id,
            table_asset_id=999999
            if problem == "unknown_table"
            else table.table_asset_id,
            action="exclude",
            reason="Invalid table review",
        )
    ]
    with pytest.raises(HTTPException) as denied:
        flow.validate_policy(
            contract.id,
            PolicyValidationRequest(
                expected_revision_id=original.id, policies=policies
            ),
        )
    assert denied.value.status_code == (422 if problem == "unknown_table" else 403)
    with pytest.raises(HTTPException):
        flow.addendum(
            contract.id,
            table.data_product_id,
            OwnerAddendumRequest(
                expected_revision_id=original.id,
                idempotency_key=uuid4(),
                policies=policies,
                reason="Invalid table review",
            ),
        )
    assert current_id(contract) == original.id


def test_no_effective_data_cannot_be_approved(generated_world: GeneratedWorld) -> None:
    # Complete exclusion may be saved for review, but cannot become an approved access contract.
    g, w = generated_world, generated_world.world
    w.requester.role = "admin"
    w.db.commit()
    contract = submit(g)
    flow = workflow(g, w.requester)
    for product in w.products:
        current = flow.pointer(contract.id, False, True)
        assert current.policies is not None and current.bindings is not None
        policies = current.policies.model_copy(deep=True)
        policies.tables.extend(
            TableAccessDecision(
                data_product_id=product.id,
                table_asset_id=t.table_asset_id,
                action="exclude",
                reason="No required output",
            )
            for t in current.bindings
            if t.data_product_id == product.id
        )
        flow.addendum(
            contract.id,
            product.id,
            OwnerAddendumRequest(
                expected_revision_id=current.id,
                idempotency_key=uuid4(),
                policies=policies,
                reason="No required output",
            ),
        )
    current = flow.pointer(contract.id, False, True)
    assert current.policies is not None and not effective_access(current.policies)
    with pytest.raises(HTTPException) as empty:
        decide(g, contract, w.owner, w.products[0].id)
    assert empty.value.status_code == 422
    assert "no effective requested data" in str(empty.value.detail)
    assert contract.effective_revision_id is None
    assert current_id(contract) == current.id
