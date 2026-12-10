"""Bounded, read-only contract review and immutable ODCS overview projections."""

from datetime import UTC

from pydantic import ValidationError
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, defer

from app.data_use_contracts.models import (
    DataUseContract,
    DataUseContractDataProduct,
    DataUseContractRevision,
)
from app.data_use_contracts.odcs_extension import included_bundle_keys
from app.data_use_contracts.revision_diff import snapshot
from app.data_use_contracts.schemas import (
    DataUseContractOverviewItem,
    DataUseContractScopeSummary,
)


def current_revision_field(name: str):
    # Correlate one pointer rather than joining history into the paginated contract population.
    return (
        select(getattr(DataUseContractRevision, name))
        .where(
            DataUseContractRevision.id == DataUseContract.current_revision_id,
            DataUseContractRevision.data_use_contract_id == DataUseContract.id,
        )
        .correlate(DataUseContract)
        .scalar_subquery()
    )


def actionable_review(user_id: int):
    # Draft snapshots cannot be approved; administrators use the separate explicit override flow.
    return (
        DataUseContract.status.in_(["proposed", "rejected"])
        & (
            (DataUseContract.current_revision_id.is_(None))
            | (current_revision_field("revision_status") != "draft")
        )
        & DataUseContract.data_products.any(
            (DataUseContractDataProduct.data_product_owner_id == user_id)
            & (DataUseContractDataProduct.approval_status == "pending")
        )
    )


def workflow_state():
    # Effective approval and a pending amendment coexist; neither pointer is rewritten for presentation.
    return case(
        (DataUseContract.current_revision_id.is_(None), None),
        # A final rejection is not an outstanding approval; other owners may still have independent decisions.
        (
            (DataUseContract.status == "rejected")
            & ~DataUseContract.data_products.any(
                DataUseContractDataProduct.approval_status == "pending"
            ),
            "rejected",
        ),
        (
            (DataUseContract.effective_revision_id.is_not(None))
            & (
                DataUseContract.current_revision_id
                != DataUseContract.effective_revision_id
            ),
            "under_amendment",
        ),
        (current_revision_field("revision_status") == "draft", "under_amendment"),
        (DataUseContract.status == "implemented", "implemented"),
        (DataUseContract.status == "approved", "approved"),
        (current_revision_field("revision_type") == "requested", "requested"),
        else_="awaiting_approval",
    )


def last_activity():
    # Immutable revision events and product decisions supplement the contract's own lifecycle timestamp.
    revision_time = (
        select(func.max(DataUseContractRevision.created_at))
        .where(DataUseContractRevision.data_use_contract_id == DataUseContract.id)
        .correlate(DataUseContract)
        .scalar_subquery()
    )
    decision_time = (
        select(func.max(DataUseContractDataProduct.approved_or_rejected_at))
        .where(DataUseContractDataProduct.data_use_contract_id == DataUseContract.id)
        .correlate(DataUseContract)
        .scalar_subquery()
    )
    return func.greatest(
        DataUseContract.updated_at,
        DataUseContract.created_at,
        func.coalesce(revision_time, DataUseContract.created_at),
        func.coalesce(decision_time, DataUseContract.created_at),
    )


def scope_summary(
    revision: DataUseContractRevision | None,
) -> DataUseContractScopeSummary | None:
    # Invalid historical bindings remain readable, with unavailable counts rather than invented zeroes.
    if revision is None:
        return None
    result = DataUseContractScopeSummary(revision_number=revision.revision_number)
    metadata = revision.request_context.get("revision_request")
    validation = metadata.get("validation") if isinstance(metadata, dict) else None
    if isinstance(validation, dict):
        result.validation_status = (
            "valid"
            if validation.get("valid") is True
            else "invalid"
            if validation.get("valid") is False
            else "unknown"
        )
    try:
        scope = snapshot(revision)
    except (ValidationError, ValueError, TypeError, KeyError):
        return result
    if not scope.bindings_complete:
        return result
    if scope.bundles:
        result.bundle_count = len(scope.bundles)
        result.included_bundle_count = len(included_bundle_keys(scope.policies))
        if not scope.tables:
            return result
    # Stable Asset IDs deduplicate shared tables/columns; masking retains output, exclusion removes it.
    excluded = {
        (t.data_product_id, t.table_asset_id)
        for t in scope.policies.tables
        if t.action == "exclude"
    }
    result.table_count = len(
        {
            table.table_asset_id
            for table in scope.tables
            if (table.data_product_id, table.table_asset_id) not in excluded
        }
    )
    result.projected_column_count = len(
        {
            column.column_asset_id
            for column in scope.policies.columns
            if column.action != "exclude"
            and (column.data_product_id, column.table_asset_id) not in excluded
        }
    )
    return result


def enrich_page(
    db: Session,
    contracts: list[DataUseContract],
    items: dict[int, DataUseContractOverviewItem],
) -> None:
    # Two batch reads cover all revision pointers and event aggregates, independently of page size.
    pointers = {
        pointer
        for contract in contracts
        for pointer in (
            contract.current_revision_id,
            contract.effective_revision_id,
            contract.implemented_revision_id,
        )
        if pointer is not None
    }
    revisions = (
        {
            row.id: row
            for row in db.scalars(
                select(DataUseContractRevision)
                .options(defer(DataUseContractRevision.odcs_yaml))
                .where(DataUseContractRevision.id.in_(pointers))
            )
        }
        if pointers
        else {}
    )
    events = db.execute(
        select(
            DataUseContract.id,
            workflow_state(),
            last_activity(),
            select(func.count())
            .select_from(DataUseContractRevision)
            .where(
                DataUseContractRevision.data_use_contract_id == DataUseContract.id,
                DataUseContractRevision.revision_type == "addendum",
                DataUseContractRevision.revision_status != "draft",
            )
            .correlate(DataUseContract)
            .scalar_subquery(),
        ).where(DataUseContract.id.in_(items))
    )
    for contract_id, state, activity, addendums in events:
        item = items[contract_id]
        item.odcs.workflow_state = state
        item.odcs.addendum_count = addendums
        item.last_activity_at = activity.replace(tzinfo=UTC)
    for contract in contracts:
        item = items[contract.id]
        # Several product assignments for the same owner count once in the owner progress indicator.
        owners: dict[int, list[str]] = {}
        for approval in item.approvals:
            owners.setdefault(approval.owner.id, []).append(approval.status)
        item.owner_approval_summary.total = len(owners)
        for decisions in owners.values():
            if "rejected" in decisions:
                item.owner_approval_summary.rejected += 1
            elif "pending" in decisions:
                item.owner_approval_summary.pending += 1
            else:
                item.owner_approval_summary.approved += 1
        item.odcs.current = scope_summary(
            revisions.get(contract.current_revision_id or 0)
        )
        item.odcs.effective = scope_summary(
            revisions.get(contract.effective_revision_id or 0)
        )
        item.odcs.implemented = scope_summary(
            revisions.get(contract.implemented_revision_id or 0)
        )
        # Reopened approvals clear their old decision pointer; effective product scope is the retained evidence.
        effective = revisions.get(contract.effective_revision_id or 0)
        if effective is not None:
            try:
                prior_products = {
                    table.data_product_id for table in snapshot(effective).tables
                }
            except (ValidationError, ValueError, TypeError, KeyError):
                prior_products = set()
            for approval in item.approvals:
                approval.reapproval_required = (
                    approval.status == "pending"
                    and approval.data_product_id in prior_products
                )
        # A broken current pointer or staged draft cannot advertise an executable review.
        current = revisions.get(contract.current_revision_id or 0)
        if contract.current_revision_id is not None and (
            current is None or current.revision_status == "draft"
        ):
            item.requires_my_review = False
            item.review_data_product_id = None
