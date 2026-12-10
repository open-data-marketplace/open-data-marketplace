"""DUC scope authority follows the submitted approval assignment, not current Product ownership."""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, SessionTransaction

from app.authorization import policy
from app.data_use_contracts import service
from app.data_use_contracts.models import (
    DataUseContract,
    DataUseContractDataProduct,
    DataUseContractRevision,
)
from app.data_use_contracts.odcs_extension import included_bundle_keys
from app.data_use_contracts.odcs_metadata import without_revision_metadata
from app.data_use_contracts.revision_diff import (
    product_ids,
    product_value,
    semantic_equal,
)
from app.data_use_contracts.revision_schemas import ScopeSnapshot
from app.tags.authorization import require_enabled_user
from app.users.model import User


class ContractScopeAuthorizationService:
    def __init__(self, db: Session, actor: User) -> None:
        # Reusable services enforce identity even when called outside the HTTP dependency chain.
        require_enabled_user(actor)
        self.db, self.actor = db, actor
        self._locked_transactions: dict[int, SessionTransaction] = {}

    def has_current_lock(self, contract_id: int) -> bool:
        # A checked lock is valid only within the transaction that acquired it.
        transaction = self.db.get_transaction()
        return (
            transaction is not None
            and self._locked_transactions.get(contract_id) is transaction
        )

    def contract(self, contract_id: int, *, lock: bool = False) -> DataUseContract:
        # Ordinary historical reads must not overwrite fresh locked state under MySQL REPEATABLE READ.
        checked = self.has_current_lock(contract_id)
        if not lock and not checked:
            return service.read_data_use_contract(contract_id, self.db, self.actor)
        if not checked:
            service.read_data_use_contract(contract_id, self.db, self.actor)
        locked = self.db.scalar(
            select(DataUseContract)
            .where(DataUseContract.id == contract_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if locked is None:
            raise HTTPException(404, "Data use contract not found")
        transaction = self.db.get_transaction()
        assert transaction is not None
        self._locked_transactions[contract_id] = transaction
        return locked

    def assignments(
        self, contract: DataUseContract, *, lock: bool = False
    ) -> dict[int, DataUseContractDataProduct]:
        # The copied accountable owner is the only owner authority for this usage request.
        query = (
            select(DataUseContractDataProduct)
            .where(DataUseContractDataProduct.data_use_contract_id == contract.id)
            .order_by(DataUseContractDataProduct.id)
        )
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        return {row.data_product_id: row for row in self.db.scalars(query)}

    def require_scope(
        self,
        contract: DataUseContract,
        current: DataUseContractRevision | None,
        before: ScopeSnapshot,
        after: ScopeSnapshot,
        *,
        lock: bool = False,
    ) -> set[int]:
        # Cross-product changes fail before target validation can disclose unrelated catalogue details.
        assignments = self.assignments(contract, lock=lock)
        all_ids = product_ids(before) | product_ids(after)
        if not all_ids <= assignments.keys():
            raise HTTPException(
                403, "Proposed scope contains a product outside this Data Use Contract"
            )
        changed = {
            identity
            for identity in all_ids
            if not semantic_equal(
                product_value(before, identity), product_value(after, identity)
            )
        }
        if current is None:
            if (
                not policy.is_data_use_contract_requester(contract, self.actor)
                or contract.status != "proposed"
                or any(row.approval_status != "pending" for row in assignments.values())
            ):
                raise HTTPException(
                    403,
                    "Only the requester may capture an initial draft while all approvals are pending",
                )
            return changed
        if not before.bindings_complete:
            raise HTTPException(
                422,
                "The current historical revision lacks validated Asset bindings; an explicit baseline integration is required before scope mutation",
            )
        if (
            before.policies.target != after.policies.target
            or not semantic_equal(
                without_revision_metadata(before.document_properties),
                without_revision_metadata(after.document_properties),
            )
            or not semantic_equal(
                list(before.policies.shared_conditions),
                list(after.policies.shared_conditions),
            )
        ):
            raise HTTPException(
                403,
                "Product owners cannot change shared ODCS terms or shared conditions",
            )
        owned = {
            identity
            for identity, row in assignments.items()
            if policy.can_edit_data_use_contract_scope(row, self.actor)
            and row.approval_status in {"pending", "approved"}
        }
        if contract.status != "proposed" or not owned or not changed <= owned:
            raise HTTPException(
                403,
                "Only the assigned approval owner or an administrator may change this product scope",
            )
        return changed

    def require_requested_boundary(
        self, requested: ScopeSnapshot, proposed: ScopeSnapshot
    ) -> None:
        # Owners may restrict the consumer's requested projection, never silently enlarge it.
        if requested.bundles != proposed.bundles or not included_bundle_keys(
            proposed.policies
        ) <= included_bundle_keys(requested.policies):
            raise HTTPException(
                403, "Bundle access must remain inside the original consumer request"
            )
        original_tables = {
            (t.data_product_id, t.table_asset_id): {
                c.column_asset_id for c in t.columns
            }
            for t in requested.tables
        }
        for table in proposed.tables:
            original_columns = original_tables.get(
                (table.data_product_id, table.table_asset_id)
            )
            if (
                original_columns is None
                or not {c.column_asset_id for c in table.columns} <= original_columns
            ):
                raise HTTPException(
                    403,
                    "A product scope cannot add tables or columns outside the original consumer request",
                )
        original_policies = {
            (c.data_product_id, c.table_asset_id, c.column_asset_id): c
            for c in requested.policies.columns
        }
        # Re-inclusion restores only originally requested tables, never a wider consumer projection.
        original_excluded = {
            (t.data_product_id, t.table_asset_id)
            for t in requested.policies.tables
            if t.action == "exclude"
        }
        excluded = {
            (t.data_product_id, t.table_asset_id)
            for t in proposed.policies.tables
            if t.action == "exclude"
        }
        if not original_excluded <= excluded or any(
            (t.data_product_id, t.table_asset_id) not in original_tables
            for t in proposed.policies.tables
        ):
            raise HTTPException(
                403, "Table access must remain inside the original consumer request"
            )
        for column in proposed.policies.columns:
            old = original_policies.get(
                (column.data_product_id, column.table_asset_id, column.column_asset_id)
            )
            if column.action != "exclude" and (old is None or old.action == "exclude"):
                raise HTTPException(
                    403,
                    "A column not requested for access cannot be included or masked",
                )
            if old and old.action == "mask" and column.action != "exclude":
                fields = (
                    "action",
                    "masking_policy_id",
                    "masking_policy_version",
                    "parameters",
                    "expected_output_type",
                )
                if any(
                    not semantic_equal(
                        old.model_dump(mode="json")[field],
                        column.model_dump(mode="json")[field],
                    )
                    for field in fields
                ):
                    raise HTTPException(
                        403,
                        "The consumer's original masking requirement cannot be weakened or replaced",
                    )
        proposed_filters = {row.filter_id: row for row in proposed.policies.row_filters}
        for original in requested.policies.row_filters:
            candidate = proposed_filters.get(original.filter_id)
            if candidate is None or not semantic_equal(
                candidate.model_dump(mode="json", exclude={"reason"}),
                original.model_dump(mode="json", exclude={"reason"}),
            ):
                raise HTTPException(
                    403,
                    "Original consumer row restrictions cannot be removed or replaced",
                )
        proposed_conditions = {
            p.data_product_id: set(p.conditions)
            for p in proposed.policies.product_conditions
        }
        for original in requested.policies.product_conditions:
            if not set(original.conditions) <= proposed_conditions.get(
                original.data_product_id, set()
            ):
                raise HTTPException(
                    403, "Original consumer usage restrictions cannot be removed"
                )
