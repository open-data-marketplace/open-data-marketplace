"""Immutable owner addendums, copied accountability and atomic multi-owner approval."""

from typing import Literal
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from app.data_use_contracts import service
from app.data_use_contracts.filter_predicates import FilterComparison
from app.data_use_contracts.models import DataUseContract, DataUseContractRevision
from app.data_use_contracts.odcs_extension import (
    SCOPE_PROPERTY,
    ContractScope,
    custom_value,
    effective_access,
)
from app.data_use_contracts.owner_workflow import (
    ConsumerAmendmentRequest,
    OwnerAddendumRequest,
    OwnerWorkflow,
    fingerprint,
)
from app.data_use_contracts.policies import AccessPolicies
from app.data_use_contracts.revision_diff import snapshot
from app.data_use_contracts.revision_runtime import get_revision_runtime
from app.data_use_contracts.revision_schemas import RowFilterPolicy
from app.users.model import User
from tests.data_use_contracts.test_data_use_contracts_mysql import (
    pytestmark as pytestmark,
)
from tests.data_use_contracts.test_data_use_contracts_mysql import world as world
from tests.data_use_contracts.test_duc_generation_mysql import (
    GeneratedWorld,
    request,
    revision,
)
from tests.data_use_contracts.test_duc_generation_mysql import (
    generated_world as generated_world,
)


def current_id(contract: DataUseContract) -> int:
    # Revision-bearing test contracts must always expose their current evidence pointer.
    assert contract.current_revision_id is not None
    return contract.current_revision_id


def workflow(g: GeneratedWorld, actor: User | None = None) -> OwnerWorkflow:
    # Exercise checked business services using the real pinned validator and reviewed masking registry.
    return OwnerWorkflow(g.world.db, actor or g.world.owner, get_revision_runtime())


def submit(g: GeneratedWorld):
    # Every scenario uses the production session's explicit-flush behavior and real consolidated submission path.
    g.world.db.autoflush = False
    return service.create_data_use_contract(
        request(g.world), g.world.db, g.world.requester
    )


def decide(g: GeneratedWorld, contract, owner: User, product_id: int, **kwargs):
    # Approval confirms both the current revision and its exact product-only projection fingerprint.
    flow = workflow(g, owner)
    scope = flow.scope(contract.id, product_id)
    return flow.decision(
        contract.id,
        product_id,
        expected_revision_id=scope.revision_id,
        expected_scope_hash=scope.scope_hash,
        key=uuid4(),
        decision="approved",
        reason="Reviewed",
        **kwargs,
    )


@pytest.mark.parametrize("admin_override", [False, True])
def test_approval_saves_addendum_atomically_and_retries_once(
    generated_world: GeneratedWorld, admin_override: bool
) -> None:
    # One decision stores the selected restrictions and motivation without a separately committed addendum.
    g, w = generated_world, generated_world.world
    contract = submit(g)
    root = revision(w, contract)
    actor = w.owner
    if admin_override:
        actor = w.requester
        actor.role = "admin"
        w.db.commit()
    flow = workflow(g, actor)
    scope = flow.scope(contract.id, w.products[0].id)
    policies = snapshot(root).policies.model_copy(deep=True)
    column = next(c for c in policies.columns if c.data_product_id == w.products[0].id)
    column.action = "exclude"
    original_owner = next(
        row.data_product_owner_id
        for row in contract.data_products
        if row.data_product_id == w.products[0].id
    )
    data = {
        "expected_revision_id": scope.revision_id,
        "approved_scope_hash": scope.scope_hash,
        "idempotency_key": uuid4(),
        "policies": policies,
        "addendum_reason": "Minimize sensitive data",
    }
    if admin_override:
        result = service.admin_approve_data_product(
            contract.id, w.products[0].id, w.db, actor, "Governance override", **data
        )
    else:
        result = service.approve_data_product(
            contract.id, w.products[0].id, w.db, actor, **data
        )
    saved = flow.revision(contract.id, current_id(contract))
    assert saved.revision_number == 2 and saved.revision_type == "approval"
    assert result.approval_status == "approved"
    assert result.approved_scope_hash == fingerprint(snapshot(saved), w.products[0].id)
    assert result.data_product_owner_id == original_owner
    assert result.is_admin_override is admin_override
    assert result.approval_comment == (
        "Governance override" if admin_override else None
    )
    assert saved.change_summary == "Minimize sensitive data"
    assert snapshot(saved).policies.columns[0].action == "exclude"
    assert saved.addendums["changes"]
    assert snapshot(root).policies.columns[0].action == "include"
    # The identical retry reuses its receipt, even though its baseline is now historical.
    flow.decision(
        contract.id,
        w.products[0].id,
        expected_revision_id=scope.revision_id,
        expected_scope_hash=scope.scope_hash,
        key=data["idempotency_key"],
        decision="approved",
        reason="Governance override" if admin_override else None,
        override=admin_override,
        policies=policies,
        addendum_reason="Minimize sensitive data",
    )
    assert current_id(contract) == saved.id
    decide(g, contract, g.owner_two, w.products[1].id)
    assert contract.status == "approved"
    assert contract.effective_revision_id == current_id(contract)
    assert contract.implemented_revision_id is None


@pytest.mark.parametrize(
    ("problem", "status"),
    [
        ("missing_reason", 422),
        ("other_product", 403),
        ("stale", 409),
        ("invalid_policy", 422),
    ],
)
def test_failed_combined_approval_saves_neither_addendum_nor_decision(
    generated_world: GeneratedWorld, problem: str, status: int
) -> None:
    # Invalid or outdated selections cannot leave a partial addendum in permanent history.
    g, w = generated_world, generated_world.world
    contract = submit(g)
    root = revision(w, contract)
    flow = workflow(g)
    scope = flow.scope(contract.id, w.products[0].id)
    policies = snapshot(root).policies.model_copy(deep=True)
    column = next(c for c in policies.columns if c.data_product_id == w.products[0].id)
    column.action = "exclude"
    if problem == "other_product":
        next(
            c for c in policies.columns if c.data_product_id == w.products[1].id
        ).action = "exclude"
    if problem == "invalid_policy":
        column.action = "mask"
        column.masking_policy_id = "unreviewed-policy"
        column.masking_policy_version = "1"
        column.expected_output_type = "string"
    with pytest.raises(HTTPException) as failure:
        service.approve_data_product(
            contract.id,
            w.products[0].id,
            w.db,
            w.owner,
            expected_revision_id=root.id + 1000 if problem == "stale" else root.id,
            approved_scope_hash=scope.scope_hash,
            idempotency_key=uuid4(),
            policies=policies,
            addendum_reason=None
            if problem == "missing_reason"
            else "Minimize sensitive data",
        )
    assert failure.value.status_code == status
    assert current_id(contract) == root.id
    assert all(row.approval_status == "pending" for row in contract.data_products)
    assert snapshot(revision(w, contract)).policies.columns[0].action == "include"


def test_acceptance_two_owners_five_revisions(generated_world: GeneratedWorld) -> None:
    # Two independent owners produce exactly the five requested, addendum and approval events.
    g, w = generated_world, generated_world.world
    # Real connector identifiers, rather than display aliases, name the acceptance scenario's sensitive columns.
    for column, name in [
        (g.catalogue.columns[0][4], "date_of_birth"),
        (g.catalogue.columns[0][1], "email_address"),
        (g.catalogue.columns[1][1], "country_code"),
    ]:
        column.name = name
        assert column.external_qualified_name is not None
        column.external_qualified_name = (
            column.external_qualified_name.rsplit("/", 1)[0] + "/" + name
        )
    w.db.commit()
    contract = submit(g)
    root = revision(w, contract)
    original = snapshot(root).policies.model_dump(mode="json")
    flow = workflow(g)
    policies = snapshot(root).policies.model_copy(deep=True)
    first = [
        column
        for column in policies.columns
        if column.data_product_id == w.products[0].id
    ]
    first[4].action = "exclude"  # date_of_birth source type DATE
    first[1].action = "mask"  # email_address source type VARCHAR
    first[1].masking_policy_id = "redact"
    first[1].masking_policy_version = "1"
    first[1].expected_output_type = "string"
    first[1].parameters = {"replacement": "[REDACTED]"}
    country = first[9]  # another physical string column can filter an excluded output
    policies.row_filters.append(
        RowFilterPolicy(
            filter_id=uuid4(),
            data_product_id=country.data_product_id,
            table_asset_id=country.table_asset_id,
            predicate=FilterComparison(
                op="eq", column_asset_id=country.column_asset_id, parameter="country"
            ),
            referenced_column_asset_ids=[country.column_asset_id],
            parameters={"country": "NL"},
            reason="Dutch customers only",
        )
    )
    data = OwnerAddendumRequest(
        expected_revision_id=root.id,
        idempotency_key=uuid4(),
        policies=policies,
        reason="Minimize personal data",
    )
    second = flow.addendum(contract.id, w.products[0].id, data)
    assert second.revision_number == 2 and second.revision_status == "committed"
    assert flow.addendum(contract.id, w.products[0].id, data).id == second.id
    approval_a = decide(g, contract, w.owner, w.products[0].id)
    hash_a, decision_a = approval_a.approved_scope_hash, approval_a.decision_revision_id
    third = current_id(contract)
    assert third != second.id and contract.status == "proposed"
    policies = workflow(g).pointer(contract.id, False, True).policies
    assert policies is not None
    policies = policies.model_copy(deep=True)
    other = [
        column
        for column in policies.columns
        if column.data_product_id == w.products[1].id
    ]
    for column in other[:2]:
        column.action = "exclude"
    for condition in policies.product_conditions:
        if condition.data_product_id == w.products[1].id:
            condition.conditions = ["Use only for regional risk analysis"]
    fourth = workflow(g, g.owner_two).addendum(
        contract.id,
        w.products[1].id,
        OwnerAddendumRequest(
            expected_revision_id=third,
            idempotency_key=uuid4(),
            policies=policies,
            reason="Limit sensitive projection",
        ),
    )
    assert fourth.revision_number == 4
    assert (
        approval_a.approval_status == "approved"
        and approval_a.approved_scope_hash == hash_a
        and approval_a.decision_revision_id == decision_a
    )
    decide(g, contract, g.owner_two, w.products[1].id)
    final = flow.revision(contract.id, current_id(contract))
    assert final.revision_number == 5 and final.revision_status == "approved"
    assert contract.status == "approved" and contract.effective_revision_id == final.id
    assert contract.implemented_revision_id is None
    assert all(
        row.approval_status == "approved"
        and row.approved_scope_hash == fingerprint(snapshot(final), row.data_product_id)
        for row in contract.data_products
    )
    assert snapshot(root).policies.model_dump(mode="json") == original
    rows = list(
        w.db.scalars(
            select(DataUseContractRevision)
            .where(DataUseContractRevision.data_use_contract_id == contract.id)
            .order_by(DataUseContractRevision.revision_number)
        )
    )
    assert [row.revision_type for row in rows] == [
        "requested",
        "addendum",
        "approval",
        "addendum",
        "approval",
    ]
    changes = rows[1].addendums["changes"]
    assert isinstance(changes, list) and len(changes) >= 3
    validator = get_revision_runtime().validator
    assert validator is not None
    for row in rows:
        assert validator.validate(row.odcs_document, row.odcs_api_version) == []
    portable = ContractScope.model_validate(
        custom_value(final.odcs_document, SCOPE_PROPERTY)
    )
    assert portable.filter_previews[0].parameters == {"p0": "NL"}


@pytest.mark.parametrize("action", ["exclude", "mask", "include"])
def test_projection_changes_and_affected_approval_reopens(
    generated_world: GeneratedWorld, action: Literal["include", "exclude", "mask"]
) -> None:
    # Re-reviewing one Product cannot erase another owner's evidence or expand the requested schema.
    g, w = generated_world, generated_world.world
    contract = submit(g)
    decide(g, contract, w.owner, w.products[0].id)
    policies = workflow(g).pointer(contract.id, False, True).policies
    assert policies is not None
    column = next(
        c
        for c in policies.columns
        if c.data_product_id == w.products[0].id
        and c.column_asset_id == g.catalogue.columns[0][1].id
    )
    column.action = "exclude" if action == "include" else action
    if action == "mask":
        column.masking_policy_id = "redact"
        column.masking_policy_version = "1"
        column.parameters = {"replacement": "private"}
        column.expected_output_type = "string"
    flow = workflow(g)
    flow.addendum(
        contract.id,
        w.products[0].id,
        OwnerAddendumRequest(
            expected_revision_id=current_id(contract),
            idempotency_key=uuid4(),
            policies=policies,
            reason="Changed scope",
        ),
    )
    assigned = next(
        row for row in contract.data_products if row.data_product_id == w.products[0].id
    )
    assert (
        assigned.approval_status == "pending" and assigned.approved_scope_hash is None
    )
    if action == "include":
        column.action = "include"
        flow.addendum(
            contract.id,
            w.products[0].id,
            OwnerAddendumRequest(
                expected_revision_id=current_id(contract),
                idempotency_key=uuid4(),
                policies=policies,
                reason="Restore original requested column",
            ),
        )


@pytest.mark.parametrize(
    "problem,code",
    [
        ("cross_product", 403),
        ("wrong_owner", 403),
        ("stale", 409),
        ("bad_mask", 422),
        ("bad_type", 422),
        ("unknown_column", 422),
    ],
)
def test_invalid_addendum_is_atomic(
    generated_world: GeneratedWorld, problem: str, code: int
) -> None:
    # Authorization and validation failures leave both the original request and approvals untouched.
    g, w = generated_world, generated_world.world
    contract = submit(g)
    root_id = current_id(contract)
    policies = workflow(g).pointer(contract.id, False, True).policies
    assert policies is not None
    target = policies.columns[0]
    target.action = "exclude"
    if problem == "cross_product":
        target = next(
            c for c in policies.columns if c.data_product_id == w.products[1].id
        )
        target.action = "exclude"
    if problem == "bad_mask":
        target.action = "mask"
        (
            target.masking_policy_id,
            target.masking_policy_version,
            target.expected_output_type,
        ) = "raw-sql", "1", "string"
    if problem in {"bad_type", "unknown_column"}:
        column_id = target.column_asset_id if problem == "bad_type" else 2147483640
        policies.row_filters.append(
            RowFilterPolicy(
                filter_id=uuid4(),
                data_product_id=target.data_product_id,
                table_asset_id=target.table_asset_id,
                predicate=FilterComparison(
                    op="eq", column_asset_id=column_id, parameter="value"
                ),
                referenced_column_asset_ids=[column_id],
                parameters={"value": "0; DROP TABLE user"},
                reason="Rejected typed input",
            )
        )
    data = OwnerAddendumRequest(
        expected_revision_id=root_id + 1000 if problem == "stale" else root_id,
        idempotency_key=uuid4(),
        policies=policies,
        reason="Test rejection",
    )
    with pytest.raises(HTTPException) as failure:
        workflow(g, g.owner_two if problem == "wrong_owner" else w.owner).addendum(
            contract.id, w.products[0].id, data
        )
    assert failure.value.status_code == code
    assert contract.current_revision_id == root_id and contract.status == "proposed"
    assert (
        w.db.scalar(
            select(func.count())
            .select_from(DataUseContractRevision)
            .where(DataUseContractRevision.data_use_contract_id == contract.id)
        )
        == 1
    )


def test_consumer_amendment_preserves_effective_and_reopens_only_changed_owner(
    generated_world: GeneratedWorld,
) -> None:
    # The approved scope remains effective throughout a later review; implementation is a separate future operation.
    g, w = generated_world, generated_world.world
    contract = submit(g)
    decide(g, contract, w.owner, w.products[0].id)
    decide(g, contract, g.owner_two, w.products[1].id)
    effective = contract.effective_revision_id
    assert effective is not None
    flow = workflow(g, w.requester)
    row = flow.revision(contract.id, effective)
    proposal = flow._proposal(row)
    proposal.policies.shared_conditions.append(
        "Delete data after the agreed retention period"
    )
    # Update the validated portable extension rather than introducing a nonstandard root property.
    portable = ContractScope.model_validate(
        custom_value(proposal.odcs_document, SCOPE_PROPERTY)
    )
    portable.policies = proposal.policies
    entries = proposal.odcs_document["customProperties"]
    assert isinstance(entries, list)
    for entry in entries:
        if isinstance(entry, dict) and entry.get("property") == SCOPE_PROPERTY:
            entry["value"] = portable.model_dump(mode="json")
    data = ConsumerAmendmentRequest.model_validate(
        {
            **proposal.model_dump(mode="json"),
            "idempotency_key": str(uuid4()),
            "change_summary": "Consumer retention amendment",
        }
    )
    changed = flow.amendment(contract.id, data)
    assert changed.revision_type == "requested" and changed.revision_number == 4
    assert (
        contract.effective_revision_id == effective
        and contract.implemented_revision_id is None
    )
    assert contract.status == "proposed" and all(
        a.approval_status == "pending" for a in contract.data_products
    )
    assert flow.amendment(contract.id, data).id == changed.id


def test_rejection_and_admin_override_preserve_copied_owner(
    generated_world: GeneratedWorld,
) -> None:
    # Rejection retains all Products; an explicit administrator override records its actual decision actor.
    g, w = generated_world, generated_world.world
    contract = submit(g)
    # Copied ownership belongs to the selected Product, independent of relationship row order.
    assigned_id = next(
        row.data_product_owner_id
        for row in contract.data_products
        if row.data_product_id == w.products[0].id
    )
    w.requester.role = "admin"
    w.db.flush()
    scope = workflow(g, w.requester).scope(contract.id, w.products[0].id)
    service.admin_approve_data_product(
        contract.id,
        w.products[0].id,
        w.db,
        w.requester,
        "Exceptional reviewed permission",
        expected_revision_id=scope.revision_id,
        approved_scope_hash=scope.scope_hash,
        idempotency_key=uuid4(),
    )
    assigned = next(
        a for a in contract.data_products if a.data_product_id == w.products[0].id
    )
    assert (
        assigned.data_product_owner_id == assigned_id
        and assigned.is_admin_override
        and assigned.decision_actor_user_id == w.requester.id
    )
    flow = workflow(g, g.owner_two)
    flow.decision(
        contract.id,
        w.products[1].id,
        expected_revision_id=current_id(contract),
        expected_scope_hash=None,
        key=uuid4(),
        decision="rejected",
        reason="Purpose not acceptable",
    )
    assert (
        contract.status == "rejected"
        and len(contract.data_products) == 2
        and contract.effective_revision_id is None
    )
    assert flow.revision(contract.id, current_id(contract)).revision_type == "rejection"


@pytest.mark.parametrize(
    "transition",
    ["mask_include", "mask_change", "filter_edit", "filter_remove", "excluded_filter"],
)
def test_mask_and_filter_revisions(
    generated_world: GeneratedWorld, transition: str
) -> None:
    # Each effective policy change appends evidence; row restrictions can depend on an unprojected column.
    g = generated_world
    contract = submit(g)
    flow = workflow(g)
    current = flow.pointer(contract.id, False, True)
    assert current.policies is not None
    policies = current.policies
    column = next(
        item
        for item in policies.columns
        if item.column_asset_id == g.catalogue.columns[0][1].id
    )
    if transition.startswith("mask"):
        column.action = "mask"
        (
            column.masking_policy_id,
            column.masking_policy_version,
            column.expected_output_type,
        ) = "redact", "1", "string"
        column.parameters = {"replacement": "private"}
    else:
        column.action = "exclude" if transition == "excluded_filter" else "include"
        policies.row_filters.append(
            RowFilterPolicy(
                filter_id=uuid4(),
                data_product_id=column.data_product_id,
                table_asset_id=column.table_asset_id,
                predicate=FilterComparison(
                    op="eq", column_asset_id=column.column_asset_id, parameter="country"
                ),
                referenced_column_asset_ids=[column.column_asset_id],
                parameters={"country": "NL"},
                reason="Regional restriction",
            )
        )
    result = flow.addendum(
        contract.id,
        column.data_product_id,
        OwnerAddendumRequest(
            expected_revision_id=current.id,
            idempotency_key=uuid4(),
            policies=policies,
            reason="First reviewed restriction",
        ),
    )
    assert result.policies is not None
    policies = result.policies
    column = next(
        item
        for item in policies.columns
        if item.column_asset_id == column.column_asset_id
    )
    if transition == "mask_include":
        column.action = "include"
        column.masking_policy_id = column.masking_policy_version = (
            column.expected_output_type
        ) = None
        column.parameters = {}
    elif transition == "mask_change":
        column.parameters = {"replacement": "redacted"}
    elif transition == "filter_remove":
        policies.row_filters = []
    else:
        # Apparent SQL is retained only as a bound string literal, absent from the generated WHERE preview.
        policies.row_filters[0].parameters = {"country": "NL'; DROP TABLE users; --"}
    updated = flow.addendum(
        contract.id,
        column.data_product_id,
        OwnerAddendumRequest(
            expected_revision_id=result.id,
            idempotency_key=uuid4(),
            policies=policies,
            reason="Second reviewed restriction",
        ),
    )
    assert updated.revision_number == 3
    row = flow.revision(contract.id, updated.id)
    assert AccessPolicies.model_validate(row.addendums).changes
    portable = ContractScope.model_validate(
        custom_value(row.odcs_document, SCOPE_PROPERTY)
    )
    if transition in {"filter_edit", "excluded_filter"}:
        assert "DROP" not in portable.filter_previews[0].where_preview
        assert "DROP" in str(portable.filter_previews[0].parameters)


def test_product_amendment_retains_other_approval_and_implemented_scope(
    generated_world: GeneratedWorld,
) -> None:
    # A later approved specification does not silently become the actually implemented access scope.
    g, w = generated_world, generated_world.world
    contract = submit(g)
    decide(g, contract, w.owner, w.products[0].id)
    decide(g, contract, g.owner_two, w.products[1].id)
    effective = contract.effective_revision_id
    assert effective is not None
    contract.implemented_revision_id = effective
    contract.status = "implemented"
    w.db.commit()
    flow = workflow(g, w.requester)
    proposal = flow._proposal(flow.revision(contract.id, effective))
    next(
        column
        for column in proposal.policies.columns
        if column.data_product_id == w.products[1].id
    ).action = "exclude"
    entries = proposal.odcs_document["customProperties"]
    assert isinstance(entries, list)
    portable = ContractScope.model_validate(
        custom_value(proposal.odcs_document, SCOPE_PROPERTY)
    )
    portable.policies = proposal.policies
    portable.effective_access = effective_access(proposal.policies)
    for entry in entries:
        if isinstance(entry, dict) and entry.get("property") == SCOPE_PROPERTY:
            entry["value"] = portable.model_dump(mode="json")
    amended = flow.amendment(
        contract.id,
        ConsumerAmendmentRequest.model_validate(
            {
                **proposal.model_dump(mode="json"),
                "idempotency_key": str(uuid4()),
                "change_summary": "Consumer requests a narrower Product B scope",
            }
        ),
    )
    assert amended.revision_number == 4 and contract.effective_revision_id == effective
    first = next(
        row for row in contract.data_products if row.data_product_id == w.products[0].id
    )
    assert first.approval_status == "approved" and first.approved_scope_hash is not None
    decide(g, contract, g.owner_two, w.products[1].id)
    assert contract.status == "approved" and contract.effective_revision_id != effective
    assert contract.implemented_revision_id == effective


def test_missing_confirmation_and_copied_owner_reassignment(
    generated_world: GeneratedWorld,
) -> None:
    # Current catalogue ownership cannot take over the copied assignment or bypass revision confirmation.
    g, w = generated_world, generated_world.world
    contract = submit(g)
    w.products[0].data_product_owner_id = g.owner_two.id
    w.db.commit()
    with pytest.raises(HTTPException) as unauthorized:
        workflow(g, g.owner_two).scope(contract.id, w.products[0].id)
    assert unauthorized.value.status_code == 403
    with pytest.raises(HTTPException) as missing:
        service.approve_data_product(contract.id, w.products[0].id, w.db, w.owner)
    assert missing.value.status_code == 422
    decide(g, contract, w.owner, w.products[0].id)


def test_failed_official_validation_rolls_back_addendum(
    generated_world: GeneratedWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    # No partial approval invalidation survives a failed official-schema check.
    from app.data_use_contracts.odcs_validation import PinnedODCSValidator
    from app.data_use_contracts.revision_schemas import ValidationIssue

    g, w = generated_world, generated_world.world
    contract = submit(g)
    decide(g, contract, w.owner, w.products[0].id)
    prior = current_id(contract)
    flow = workflow(g)
    policies = snapshot(flow.revision(contract.id, prior)).policies
    policies.columns[0].action = "exclude"
    monkeypatch.setattr(
        PinnedODCSValidator,
        "validate",
        lambda *args: [
            ValidationIssue(
                layer="official",
                code="ODCS_SCHEMA",
                path="kind",
                message="Invalid standard field",
            )
        ],
    )
    with pytest.raises(HTTPException) as rejected:
        flow.addendum(
            contract.id,
            w.products[0].id,
            OwnerAddendumRequest(
                expected_revision_id=prior,
                idempotency_key=uuid4(),
                policies=policies,
                reason="Must roll back",
            ),
        )
    assert rejected.value.status_code == 422 and current_id(contract) == prior
    assert (
        next(
            row
            for row in contract.data_products
            if row.data_product_id == w.products[0].id
        ).approval_status
        == "approved"
    )


@pytest.mark.parametrize("administrator", [False, True])
def test_owner_workflow_http_contract_and_idempotent_decision(
    generated_world: GeneratedWorld,
    administrator: bool,
) -> None:
    # Existing decision routes and new policy resources expose the same checked transactional workflow.
    from fastapi.testclient import TestClient

    from app.core.database.session import get_db
    from app.core.dependencies import get_current_user
    from app.main import app

    g, w = generated_world, generated_world.world
    if administrator:
        w.requester.role = "admin"
        w.db.commit()
    contract = submit(g)

    def session():
        # Keep HTTP calls inside the rollback-isolated PostgreSQL fixture.
        yield w.db

    def actor():
        # An administrator who is not an assigned owner follows the same validate-then-save flow.
        if administrator:
            return w.requester
        return w.owner

    previous = dict(app.dependency_overrides)
    app.dependency_overrides[get_db] = session
    app.dependency_overrides[get_current_user] = actor
    try:
        api = TestClient(app)
        prefix = f"/data-use-contracts/{contract.id}"
        scope = api.get(f"{prefix}/data-products/{w.products[0].id}/approval-scope")
        assert scope.status_code == 200
        masks = api.get(f"{prefix}/access-policies/masking-catalog")
        assert masks.status_code == 200 and [
            item["policy_id"] for item in masks.json()
        ] == ["redact"]
        policies = workflow(g).pointer(contract.id, False, True).policies
        assert policies is not None
        original_revision = current_id(contract)
        # Owners cannot validate an addendum that changes another owner's Product.
        if not administrator:
            foreign = policies.model_copy(deep=True)
            next(
                c for c in foreign.columns if c.data_product_id == w.products[1].id
            ).action = "exclude"
            denied = api.post(
                f"{prefix}/access-policies/validate",
                json={
                    "expected_revision_id": original_revision,
                    "policies": foreign.model_dump(mode="json"),
                },
            )
            assert denied.status_code == 403, denied.text
            assert current_id(contract) == original_revision
        policies.columns[0].action = "exclude"
        # Save Addendum validates first; both owners and administrators must pass this gate.
        validated = api.post(
            f"{prefix}/access-policies/validate",
            json={
                "expected_revision_id": original_revision,
                "policies": policies.model_dump(mode="json"),
            },
        )
        assert validated.status_code == 200, validated.text
        assert validated.json()["valid"]
        assert current_id(contract) == original_revision
        result = api.post(
            f"{prefix}/data-products/{w.products[0].id}/addendums",
            json={
                "expected_revision_id": current_id(contract),
                "idempotency_key": str(uuid4()),
                "policies": policies.model_dump(mode="json"),
                "reason": "Owner excludes unnecessary column",
            },
        )
        assert result.status_code == 201, result.text
        assert result.json()["author"]["user_id"] == actor().id
        assigned = next(
            row
            for row in contract.data_products
            if row.data_product_id == w.products[0].id
        )
        assert assigned.data_product_owner_id == w.owner.id
        assert result.json()["committed_changes"][0][
            "resulting_revision_id"
        ] == current_id(contract)
        checked = api.get(
            f"{prefix}/data-products/{w.products[0].id}/approval-scope"
        ).json()
        body = {
            "expected_revision_id": checked["revision_id"],
            "approved_scope_hash": checked["scope_hash"],
            "idempotency_key": str(uuid4()),
            "approval_comment": "   ",
        }
        approved = api.post(
            f"{prefix}/data-products/{w.products[0].id}/approve", json=body
        )
        if administrator:
            # Saving an administrator addendum does not grant the copied owner's approval authority.
            assert approved.status_code == 403, approved.text
            assert assigned.approval_status == "pending"
            return
        assert approved.status_code == 200, approved.text
        # Approval responses may list another Product first; verify the exact Product just approved.
        approved_product = next(
            row
            for row in approved.json()["data_products"]
            if row["data_product_id"] == w.products[0].id
        )
        assert approved_product["approval_status"] == "approved"
        assert approved_product["approved_scope_hash"] == checked["scope_hash"]
        saved = current_id(contract)
        assert (
            api.post(
                f"{prefix}/data-products/{w.products[0].id}/approve", json=body
            ).status_code
            == 200
        )
        assert current_id(contract) == saved
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


def test_current_revision_requires_matching_fingerprint(
    generated_world: GeneratedWorld,
) -> None:
    # A correct revision ID cannot approve a different Product projection fingerprint.
    g, w = generated_world, generated_world.world
    contract = submit(g)
    flow = workflow(g)
    with pytest.raises(HTTPException) as stale:
        flow.decision(
            contract.id,
            w.products[0].id,
            expected_revision_id=current_id(contract),
            expected_scope_hash="0" * 64,
            key=uuid4(),
            decision="approved",
            reason=None,
        )
    assert stale.value.status_code == 409
    assert all(row.approval_status == "pending" for row in contract.data_products)
    assert flow.pointer(contract.id, False, False).revision_number == 1


def test_immutable_draft_requires_author_commit_before_approval(
    generated_world: GeneratedWorld,
) -> None:
    # A saved draft remains evidence; commitment is another revision rather than an in-place lifecycle update.
    from app.data_use_contracts.revision_schemas import DraftRevisionRequest

    g, w = generated_world, generated_world.world
    contract = submit(g)
    flow = workflow(g)
    proposal = flow._proposal(flow.revision(contract.id, current_id(contract)))
    proposal.policies.columns[0].action = "exclude"
    portable = ContractScope.model_validate(
        custom_value(proposal.odcs_document, SCOPE_PROPERTY)
    )
    portable.policies = proposal.policies
    entries = proposal.odcs_document["customProperties"]
    assert isinstance(entries, list)
    for entry in entries:
        if isinstance(entry, dict) and entry.get("property") == SCOPE_PROPERTY:
            entry["value"] = portable.model_dump(mode="json")
    draft = flow.draft(
        contract.id,
        DraftRevisionRequest.model_validate(
            {**proposal.model_dump(mode="json"), "idempotency_key": str(uuid4())}
        ),
    ).revision
    # A second draft by the same owner must not hide the first draft's change from the committed audit.
    next_proposal = flow._proposal(flow.revision(contract.id, draft.id))
    next_proposal.policies.columns[1].action = "exclude"
    portable = ContractScope.model_validate(
        custom_value(next_proposal.odcs_document, SCOPE_PROPERTY)
    )
    portable.policies = next_proposal.policies
    entries = next_proposal.odcs_document["customProperties"]
    assert isinstance(entries, list)
    for entry in entries:
        if isinstance(entry, dict) and entry.get("property") == SCOPE_PROPERTY:
            entry["value"] = portable.model_dump(mode="json")
    draft = flow.draft(
        contract.id,
        DraftRevisionRequest.model_validate(
            {**next_proposal.model_dump(mode="json"), "idempotency_key": str(uuid4())}
        ),
    ).revision
    with pytest.raises(HTTPException) as unresolved:
        decide(g, contract, w.owner, w.products[0].id)
    assert unresolved.value.status_code == 409
    assert draft.policies is not None
    data = OwnerAddendumRequest(
        expected_revision_id=draft.id,
        idempotency_key=uuid4(),
        policies=draft.policies,
        reason="Commit the reviewed restriction",
    )
    committed = flow.addendum(contract.id, w.products[0].id, data)
    assert committed.revision_number == 4 and committed.revision_status == "committed"
    assert flow.revision(contract.id, draft.id).revision_status == "draft"
    assert {
        change.column_asset_id
        for change in committed.committed_changes
        if change.column_asset_id is not None
    } == {g.catalogue.columns[0][0].id, g.catalogue.columns[0][1].id}
    with pytest.raises(HTTPException) as conflict:
        flow.addendum(
            contract.id,
            w.products[0].id,
            data.model_copy(update={"reason": "Different intent with a reused key"}),
        )
    assert conflict.value.status_code == 409 and "Idempotency" in str(
        conflict.value.detail
    )
    decide(g, contract, w.owner, w.products[0].id)


def test_another_owner_cannot_stack_an_uncommitted_draft(
    generated_world: GeneratedWorld,
) -> None:
    # A foreign draft cannot be made committed indirectly through a second owner's own Product addendum.
    from app.data_use_contracts.revision_schemas import DraftRevisionRequest

    g, w = generated_world, generated_world.world
    contract = submit(g)

    def draft_request(flow: OwnerWorkflow, product_id: int) -> DraftRevisionRequest:
        # Retain the other Product's complete snapshot while changing only this owner's policy.
        row = flow.revision(contract.id, current_id(contract))
        proposal = flow._proposal(row)
        next(
            column
            for column in proposal.policies.columns
            if column.data_product_id == product_id
        ).action = "exclude"
        portable = ContractScope.model_validate(
            custom_value(proposal.odcs_document, SCOPE_PROPERTY)
        )
        portable.policies = proposal.policies
        entries = proposal.odcs_document["customProperties"]
        assert isinstance(entries, list)
        for entry in entries:
            if isinstance(entry, dict) and entry.get("property") == SCOPE_PROPERTY:
                entry["value"] = portable.model_dump(mode="json")
        return DraftRevisionRequest.model_validate(
            {**proposal.model_dump(mode="json"), "idempotency_key": str(uuid4())}
        )

    first_owner = workflow(g)
    first = first_owner.draft(
        contract.id, draft_request(first_owner, w.products[0].id)
    ).revision
    other_owner = workflow(g, g.owner_two)
    with pytest.raises(HTTPException) as unresolved:
        other_owner.draft(contract.id, draft_request(other_owner, w.products[1].id))
    assert unresolved.value.status_code == 409
    assert current_id(contract) == first.id
    assert first.policies is not None
    committed = first_owner.addendum(
        contract.id,
        w.products[0].id,
        OwnerAddendumRequest(
            expected_revision_id=first.id,
            idempotency_key=uuid4(),
            policies=first.policies,
            reason="Author commits the draft",
        ),
    )
    assert committed.revision_status == "committed"
    second = other_owner.draft(
        contract.id, draft_request(other_owner, w.products[1].id)
    ).revision
    assert second.parent_revision_id == committed.id


def test_commit_keeps_other_product_at_its_committed_scope(
    generated_world: GeneratedWorld,
) -> None:
    # An owner assigned two Products still commits one approval scope, without retaining the other's abandoned draft changes.
    from app.data_use_contracts.revision_schemas import DraftRevisionRequest

    g, w = generated_world, generated_world.world
    w.products[1].data_product_owner_id = w.owner.id
    w.db.commit()
    contract = submit(g)
    flow = workflow(g)
    original = snapshot(flow.revision(contract.id, current_id(contract))).policies
    for product in w.products:
        proposal = flow._proposal(flow.revision(contract.id, current_id(contract)))
        next(
            column
            for column in proposal.policies.columns
            if column.data_product_id == product.id
        ).action = "exclude"
        portable = ContractScope.model_validate(
            custom_value(proposal.odcs_document, SCOPE_PROPERTY)
        )
        portable.policies = proposal.policies
        entries = proposal.odcs_document["customProperties"]
        assert isinstance(entries, list)
        for entry in entries:
            if isinstance(entry, dict) and entry.get("property") == SCOPE_PROPERTY:
                entry["value"] = portable.model_dump(mode="json")
        flow.draft(
            contract.id,
            DraftRevisionRequest.model_validate(
                {**proposal.model_dump(mode="json"), "idempotency_key": str(uuid4())}
            ),
        )
    policies = snapshot(flow.revision(contract.id, current_id(contract))).policies
    policies.columns = [
        column
        for column in policies.columns
        if column.data_product_id == w.products[0].id
    ] + [
        column.model_copy(deep=True)
        for column in original.columns
        if column.data_product_id == w.products[1].id
    ]
    result = flow.addendum(
        contract.id,
        w.products[0].id,
        OwnerAddendumRequest(
            expected_revision_id=current_id(contract),
            idempotency_key=uuid4(),
            policies=policies,
            reason="Commit Product A only",
        ),
    )
    row = flow.revision(contract.id, result.id)
    stored = AccessPolicies.model_validate(row.addendums)
    other = next(
        product
        for product in stored.products
        if product.data_product_id == w.products[1].id
    )
    assert all(
        column.action == "include" for table in other.tables for column in table.columns
    )
    assert all(
        column.action == "include"
        for column in snapshot(row).policies.columns
        if column.data_product_id == w.products[1].id
    )
    assert {change.data_product_id for change in result.committed_changes} == {
        w.products[0].id
    }


def test_detail_scope_capabilities_follow_copied_pending_assignment(
    generated_world: GeneratedWorld,
) -> None:
    # UI capabilities reflect the same historical assignment used by writes, never the Product's replacement owner.
    g, w = generated_world, generated_world.world
    contract = submit(g)
    w.products[0].data_product_owner_id = w.requester.id
    w.db.commit()
    owner_detail = service.read_data_use_contract_detail(contract.id, w.db, w.owner)
    capabilities = {
        row.data_product_id: row.can_edit_scope for row in owner_detail.data_products
    }
    assert capabilities[w.products[0].id]
    requester_detail = service.read_data_use_contract_detail(
        contract.id, w.db, w.requester
    )
    assert not any(row.can_edit_scope for row in requester_detail.data_products)
    decide(g, contract, w.owner, w.products[0].id)
    decided = service.read_data_use_contract_detail(contract.id, w.db, w.owner)
    assert not next(
        row.can_edit_scope
        for row in decided.data_products
        if row.data_product_id == w.products[0].id
    )


def test_admin_addendum_preserves_assignment_and_unaffected_approval(
    generated_world: GeneratedWorld,
) -> None:
    # Administrators use the same immutable policy workflow without inheriting an owner's identity.
    g, w = generated_world, generated_world.world
    w.requester.role = "admin"
    contract = submit(g)
    decide(g, contract, g.owner_two, w.products[1].id)
    other = next(
        a for a in contract.data_products if a.data_product_id == w.products[1].id
    )
    other_decision, other_hash = other.decision_revision_id, other.approved_scope_hash
    flow = workflow(g, w.requester)
    detail = service.read_data_use_contract_detail(contract.id, w.db, w.requester)
    # Only the still-pending Product supplies these administrator capabilities.
    pending = next(
        row for row in detail.data_products if row.data_product_id == w.products[0].id
    )
    assert pending.can_edit_scope
    assert pending.can_admin_approve
    assert not pending.can_review
    root = w.db.get(DataUseContractRevision, current_id(contract))
    assert root is not None
    policies = snapshot(root).policies.model_copy(deep=True)
    column = next(c for c in policies.columns if c.data_product_id == w.products[0].id)
    column.action = "exclude"
    data = OwnerAddendumRequest(
        expected_revision_id=root.id,
        idempotency_key=uuid4(),
        policies=policies,
        reason="Administrator reviewed the minimum necessary output",
    )
    result = flow.addendum(contract.id, w.products[0].id, data)
    assert result.author.user_id == w.requester.id
    assert flow.addendum(contract.id, w.products[0].id, data).id == result.id
    assert other.approval_status == "approved"
    assert (other.decision_revision_id, other.approved_scope_hash) == (
        other_decision,
        other_hash,
    )
    assigned = next(
        a for a in contract.data_products if a.data_product_id == w.products[0].id
    )
    assert assigned.data_product_owner_id == w.owner.id
    # The existing explicit override endpoint still requires fresh scope evidence and a reason.
    scope = flow.scope(contract.id, w.products[0].id)
    service.admin_approve_data_product(
        contract.id,
        w.products[0].id,
        w.db,
        w.requester,
        "Reviewed administrator addendum",
        expected_revision_id=scope.revision_id,
        approved_scope_hash=scope.scope_hash,
        idempotency_key=uuid4(),
    )
    assert assigned.is_admin_override
    assert assigned.decision_actor_user_id == w.requester.id
    assert assigned.data_product_owner_id == w.owner.id
    assert contract.status == "approved"


def test_admin_addendum_cannot_bundle_unrelated_product_changes(
    generated_world: GeneratedWorld,
) -> None:
    # Administrator access does not bypass the endpoint's single-Product revision boundary.
    g, w = generated_world, generated_world.world
    w.requester.role = "admin"
    contract = submit(g)
    root = revision(w, contract)
    policies = snapshot(root).policies.model_copy(deep=True)
    for product in w.products:
        next(
            c for c in policies.columns if c.data_product_id == product.id
        ).action = "exclude"
    with pytest.raises(HTTPException) as failure:
        workflow(g, w.requester).addendum(
            contract.id,
            w.products[0].id,
            OwnerAddendumRequest(
                expected_revision_id=root.id,
                idempotency_key=uuid4(),
                policies=policies,
                reason="Review both products",
            ),
        )
    assert failure.value.status_code == 403
    assert current_id(contract) == root.id
