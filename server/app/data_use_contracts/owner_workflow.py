"""Atomic owner addendums and decisions over complete, immutable ODCS evidence."""

from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import Field, JsonValue
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.audit.service import set_audit_actor
from app.authorization import policy
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contributions import require_resource_contribution
from app.data_use_contracts.bundle_scope import requested_bundles
from app.data_use_contracts.deployment_state import queue_deployment
from app.data_use_contracts.generation import product_classifications
from app.data_use_contracts.models import (
    DataUseContract,
    DataUseContractDataProduct,
    DataUseContractRevision,
)
from app.data_use_contracts.odcs_extension import (
    SCOPE_PROPERTY,
    VENDOR,
    ContractScope,
    custom_value,
    effective_access,
    effective_bundles,
    included_bundle_keys,
)
from app.data_use_contracts.odcs_metadata import require_unchanged_revision_metadata
from app.data_use_contracts.policies import (
    AccessPolicies,
    AddendumChange,
    Author,
    PolicyModel,
)
from app.data_use_contracts.policy_validation import build_snapshot, stored_policies
from app.data_use_contracts.request_risk import calculate_request_risk
from app.data_use_contracts.revision_diff import (
    compare_scopes,
    product_value,
    semantic_value,
    snapshot,
)
from app.data_use_contracts.revision_schemas import (
    AccessPolicyDocument,
    BundleDecision,
    Identity,
    ProposedRevision,
    RevisionResponse,
    ScopeSnapshot,
    Text,
)
from app.data_use_contracts.revision_service import RevisionService
from app.data_use_contracts.revisions import append_revision, canonical_hash
from app.data_use_contracts.semantic_validation import validate_marketplace_extension


class OwnerAddendumRequest(PolicyModel):
    # Owners submit structured policies; the server retains every requested schema object.
    expected_revision_id: Identity
    idempotency_key: UUID
    policies: AccessPolicyDocument
    reason: Text


class ConsumerAmendmentRequest(ProposedRevision):
    # Consumers may explicitly request revised terms or assets within the participating Products.
    idempotency_key: UUID


class BundleAmendmentRequest(PolicyModel):
    # The requester edits only bundle decisions; the server retains the existing portable declaration.
    expected_revision_id: Identity
    idempotency_key: UUID
    bundles: list[BundleDecision] = Field(min_length=1, max_length=500)
    reason: Text


class ApprovalScope(PolicyModel):
    # The confirmation binds the displayed product scope to the revision the owner actually reviewed.
    revision_id: int
    data_product_id: int
    scope_hash: str


def fingerprint(scope: ScopeSnapshot, product_id: int) -> str:
    # Audit explanations do not change access; classifications, physical bindings and shared terms do.
    value = product_value(scope, product_id)

    # Exclude only known policy explanation fields; operational parameter keys must remain hashed verbatim.
    for collection in ("columns", "row_filters"):
        entries = value.get(collection)
        if isinstance(entries, list):
            for entry in entries:
                if isinstance(entry, dict):
                    entry.pop("reason", None)
    shared = dict(scope.document_properties)
    # Server-managed revision labels and finality never change an owner's approved access obligations.
    shared.pop("version", None)
    shared.pop("status", None)
    servers = shared.pop("servers", [])
    locations = [
        table.canonical_location
        for table in scope.tables
        if table.data_product_id == product_id
    ]
    if isinstance(servers, list):
        shared["servers"] = [
            entry
            for entry in servers
            if isinstance(entry, dict)
            and isinstance(entry.get("server"), str)
            and any(
                location and location.startswith(str(entry["server"]).rstrip("/") + "/")
                for location in locations
            )
        ]
    return canonical_hash(
        semantic_value(
            {
                "fingerprint_version": 3,
                "data_product_id": product_id,
                "scope": value,
                "shared_conditions": list(scope.policies.shared_conditions),
                "shared_terms": shared,
                "target": scope.policies.target,
            }
        )
    )


class OwnerWorkflow(RevisionService):
    def _latest(
        self, contract: DataUseContract, expected: int | None
    ) -> DataUseContractRevision:
        # Serialize all writers on the contract, then read the latest committed database state.
        row = self.db.scalar(
            select(DataUseContractRevision)
            .where(DataUseContractRevision.data_use_contract_id == contract.id)
            .order_by(DataUseContractRevision.revision_number.desc())
            .limit(1)
            .with_for_update()
        )
        if row is None or row.id != expected or contract.current_revision_id != row.id:
            raise HTTPException(409, "Stale current revision; refresh before saving")
        return row

    def _assignment(
        self, contract: DataUseContract, product_id: int, *, override: bool = False
    ) -> DataUseContractDataProduct:
        # Accountability remains with the owner copied at submission, even after catalogue reassignment.
        assigned = self.authorization.assignments(contract, lock=True).get(product_id)
        if assigned is None:
            raise HTTPException(404, "Data Product is not included in this contract")
        if override:
            if not policy.can_override_data_use_contract_approval(self.actor):
                raise HTTPException(403, "Only an admin can override an approval")
        elif not policy.can_decide_data_use_contract_approval(assigned, self.actor):
            raise HTTPException(
                403, "Only the assigned Data Product approval owner can decide"
            )
        return assigned

    def _replay(
        self, contract: DataUseContract, key: UUID, digest: str
    ) -> DataUseContractRevision | None:
        # Actor-bound receipts are checked under the contract lock before optimistic concurrency.
        row = self.db.scalar(
            select(DataUseContractRevision)
            .where(
                DataUseContractRevision.data_use_contract_id == contract.id,
                DataUseContractRevision.created_by_user_id == self.actor.id,
                DataUseContractRevision.request_context["revision_request"][
                    "key"
                ].as_string()
                == str(key),
            )
            .with_for_update()
        )
        if row is not None:
            receipt = row.request_context.get("revision_request")
            if not isinstance(receipt, dict) or receipt.get("payload_hash") != digest:
                raise HTTPException(
                    409, "Idempotency key was already used for a different request"
                )
        return row

    def _proposal(
        self,
        current: DataUseContractRevision,
        policies: AccessPolicyDocument | None = None,
    ) -> ProposedRevision:
        # Complete snapshots are assembled from validated evidence, never from today's display names.
        metadata = current.request_context.get("revision_request")
        if not isinstance(metadata, dict) or not isinstance(
            metadata.get("bindings"), list
        ):
            raise HTTPException(
                422, "Historical revision requires validated Asset bindings"
            )
        return ProposedRevision.model_validate(
            {
                "expected_revision_id": current.id,
                "odcs_api_version": current.odcs_api_version,
                "odcs_document": current.odcs_document,
                "bindings": metadata["bindings"],
                "policies": (policies or snapshot(current).policies).model_dump(
                    mode="json"
                ),
                "change_summary": "Owner review",
            }
        )

    def _validated(
        self,
        contract: DataUseContract,
        proposal: ProposedRevision,
        *,
        replace_policies: bool = False,
    ) -> ScopeSnapshot:
        # Every event validates both the official document and current Marketplace obligations.
        if self.runtime.validator is None:
            raise HTTPException(503, "Official ODCS validation is unavailable")
        if proposal.odcs_api_version != "v3.2.0":
            raise HTTPException(
                422, "Owner revision workflow requires a validated ODCS v3.2.0 baseline"
            )
        if proposal.policies.target != "source_system":
            # Committed v3.2 policies always use authoritative source-specific type and physical-name checks.
            raise HTTPException(
                422,
                "Committed ODCS v3.2.0 policies require the source_system target profile",
            )
        if replace_policies:
            portable = ContractScope.model_validate(
                custom_value(proposal.odcs_document, SCOPE_PROPERTY)
            )
            portable.policies = proposal.policies
            portable.effective_access = effective_access(proposal.policies)
            portable.effective_bundles = effective_bundles(portable)
            result = self._policy_validation(contract, proposal.policies)
            portable.filter_previews = result.previews
            entries = proposal.odcs_document.get("customProperties")
            assert isinstance(entries, list)
            for entry in entries:
                if (
                    isinstance(entry, dict)
                    and entry.get("vendor") == VENDOR
                    and entry.get("property") == SCOPE_PROPERTY
                ):
                    entry["value"] = portable.model_dump(mode="json")
        else:
            result = self._policy_validation(contract, proposal.policies)
        issues = self.runtime.validator.validate(
            proposal.odcs_document, proposal.odcs_api_version
        )
        if issues:
            raise HTTPException(
                422, [issue.model_dump(mode="json") for issue in issues]
            )
        scope = build_snapshot(self.db, self.actor, proposal)
        validate_marketplace_extension(self.db, contract, proposal, result.previews)
        return scope

    def _committed_baseline(
        self, contract: DataUseContract, current: DataUseContractRevision
    ) -> DataUseContractRevision:
        # Commitment records every change since the last committed snapshot, including successive drafts by one owner.
        baseline = self.db.scalar(
            select(DataUseContractRevision)
            .where(
                DataUseContractRevision.data_use_contract_id == contract.id,
                DataUseContractRevision.revision_number < current.revision_number,
                DataUseContractRevision.revision_status != "draft",
            )
            .order_by(DataUseContractRevision.revision_number.desc())
            .limit(1)
            .with_for_update()
        )
        if baseline is None:
            raise HTTPException(
                422,
                "A committed consumer baseline is required before committing owner drafts",
            )
        return baseline

    def _append(
        self,
        contract: DataUseContract,
        current: DataUseContractRevision,
        proposal: ProposedRevision,
        scope: ScopeSnapshot,
        *,
        event: Literal["requested", "addendum", "approval", "rejection"],
        changed: set[int],
        reason: str,
        key: UUID,
        digest: str,
        approved: bool = False,
    ) -> DataUseContractRevision:
        # Explicitly retain staged decisions and reopened review state before fresh reads in autoflush-disabled sessions.
        self.db.flush()
        # Scope changes and approval provenance are kept alongside the complete ODCS snapshot.
        author = Author(user_id=self.actor.id)
        previous = (
            self._committed_baseline(contract, current)
            if current.revision_status == "draft"
            else current
        )
        products, _ = compare_scopes(snapshot(previous), scope, author, reason)
        policies = stored_policies(
            scope.policies,
            author,
            reason,
            AccessPolicies.model_validate(previous.addendums),
            changed,
            scope.tables,
        )
        now = datetime.now(UTC).isoformat()
        for product in products:
            for change in product.changes:
                policies.changes.append(
                    AddendumChange(
                        actor=author,
                        data_product_id=product.data_product_id,
                        operation=change.change_type,
                        before=change.before,
                        after=change.after,
                        reason=reason,
                        timestamp=now,
                    )
                )
            for table in product.tables:
                for change in table.changes:
                    policies.changes.append(
                        AddendumChange(
                            actor=author,
                            data_product_id=product.data_product_id,
                            table_asset_id=table.table_asset_id,
                            operation=change.change_type,
                            before=change.before,
                            after=change.after,
                            reason=reason,
                            timestamp=now,
                        )
                    )
                for column in table.columns:
                    for change in column.changes:
                        policies.changes.append(
                            AddendumChange(
                                actor=author,
                                data_product_id=product.data_product_id,
                                table_asset_id=table.table_asset_id,
                                column_asset_id=column.column_asset_id,
                                operation=change.change_type,
                                before=change.before,
                                after=change.after,
                                reason=reason,
                                timestamp=now,
                            )
                        )
        assert self.runtime.validator is not None
        reference, sha = self.runtime.validator.pin_for(proposal.odcs_api_version)
        decisions: list[JsonValue] = [
            {
                "data_product_id": row.data_product_id,
                "status": row.approval_status,
                "scope_hash": row.approved_scope_hash,
                "actor_user_id": row.decision_actor_user_id,
                "admin_override": row.is_admin_override,
                "reason": row.approval_comment,
            }
            for row in self.authorization.assignments(contract, lock=True).values()
        ]
        return append_revision(
            self.db,
            contract.id,
            revision_type=event,
            parent_revision_id=current.id,
            revision_status="approved" if approved else "committed",
            odcs_api_version=proposal.odcs_api_version,
            odcs_document=proposal.odcs_document,
            policies=policies,
            author=author,
            change_summary=reason,
            masks=self.runtime.parameter_schemas,
            allow_consumer_amendment=event == "requested",
            request_metadata={
                "key": str(key),
                "payload_hash": digest,
                "validation": {
                    "valid": True,
                    "schema_reference": reference,
                    "schema_sha256": sha,
                },
                "scope_snapshot": scope.model_dump(mode="json"),
                "bindings": [
                    binding.model_dump(mode="json") for binding in proposal.bindings
                ],
                "decisions": decisions,
                "commit_baseline_revision_id": previous.id,
            },
        )

    def scope(self, contract_id: int, product_id: int) -> ApprovalScope:
        # Owners confirm the exact product fingerprint displayed immediately before their decision.
        contract = self.authorization.contract(contract_id, lock=True)
        self._assignment(contract, product_id, override=policy.is_admin(self.actor))
        current = self._latest(contract, contract.current_revision_id)
        return ApprovalScope(
            revision_id=current.id,
            data_product_id=product_id,
            scope_hash=fingerprint(snapshot(current), product_id),
        )

    def _scope_change(
        self,
        contract: DataUseContract,
        current: DataUseContractRevision,
        product_id: int,
        policies: AccessPolicyDocument,
        reason: str,
    ) -> tuple[ProposedRevision, ScopeSnapshot, set[int]]:
        # Both standalone API addendums and approval-time addendums obey the same owner boundary.
        proposal = self._proposal(current, policies.model_copy(deep=True))
        baseline = current
        if current.revision_status == "draft":
            if (
                current.created_by_user_id != self.actor.id
                or current.parent_revision_id is None
            ):
                raise HTTPException(
                    403, "Only the draft author may commit this unresolved addendum"
                )
            baseline = self._committed_baseline(contract, current)
        before = snapshot(baseline)
        original_actions = {
            (row.data_product_id, row.bundle_asset_id): row.action
            for row in before.policies.bundles
        }
        for row in proposal.policies.bundles:
            if row.data_product_id == product_id and row.action != original_actions.get(
                (row.data_product_id, row.bundle_asset_id)
            ):
                row.reason = reason
        after = snapshot(current).model_copy(deep=True)
        after.policies = proposal.policies
        changed = self.authorization.require_scope(
            contract, baseline, before, after, lock=True
        )
        if changed != {product_id}:
            raise HTTPException(
                403 if changed else 422,
                "Commit changes only to the assigned Product scope",
            )
        requested = self.db.scalar(
            select(DataUseContractRevision)
            .where(
                DataUseContractRevision.data_use_contract_id == contract.id,
                DataUseContractRevision.revision_type == "requested",
            )
            .order_by(DataUseContractRevision.revision_number.desc())
            .limit(1)
            .with_for_update()
        )
        assert requested is not None
        self.authorization.require_requested_boundary(snapshot(requested), after)
        scope = self._validated(contract, proposal, replace_policies=True)
        return proposal, scope, changed

    def addendum(
        self, contract_id: int, product_id: int, data: OwnerAddendumRequest
    ) -> RevisionResponse:
        # A product-scoped commit retains all other owners' policies and valid approvals.
        set_audit_actor(self.db, self.actor)
        try:
            contract = self.authorization.contract(contract_id, lock=True)
            assigned = self._assignment(
                contract, product_id, override=policy.is_admin(self.actor)
            )
            require_resource_contribution(self.db, self.actor, assigned, CA.NEW_VERSION)
            digest = canonical_hash(
                {
                    "operation": "addendum",
                    "product_id": product_id,
                    "request": data.model_dump(mode="json"),
                }
            )
            replay = self._replay(contract, data.idempotency_key, digest)
            if replay is not None:
                self.db.commit()
                return self.response(contract, replay, include_document=True)
            current = self._latest(contract, data.expected_revision_id)
            proposal, scope, changed = self._scope_change(
                contract, current, product_id, data.policies, data.reason
            )
            self._reconsider(contract, scope)
            row = self._append(
                contract,
                current,
                proposal,
                scope,
                event="addendum",
                changed=changed,
                reason=data.reason,
                key=data.idempotency_key,
                digest=digest,
            )
            self.db.commit()
            return self.response(contract, row, include_document=True)
        except (HTTPException, SQLAlchemyError):
            self.db.rollback()
            raise

    def _reconsider(self, contract: DataUseContract, scope: ScopeSnapshot) -> set[int]:
        # Only a changed product fingerprint invalidates its existing approval evidence.
        changed = set()
        for product_id, assigned in self.authorization.assignments(
            contract, lock=True
        ).items():
            if (
                assigned.approval_status == "approved"
                and assigned.approved_scope_hash != fingerprint(scope, product_id)
            ):
                assigned.approval_status = "pending"
                assigned.approved_scope_hash = None
                assigned.decision_revision_id = None
                assigned.approved_or_rejected_at = None
                assigned.decision_actor_user_id = None
                assigned.is_admin_override = False
                assigned.approval_comment = None
                changed.add(product_id)
        return changed

    def decision(
        self,
        contract_id: int,
        product_id: int,
        *,
        expected_revision_id: int | None,
        expected_scope_hash: str | None,
        key: UUID | None,
        decision: Literal["approved", "rejected"],
        reason: str | None,
        override: bool = False,
        policies: AccessPolicyDocument | None = None,
        addendum_reason: str | None = None,
    ) -> DataUseContractDataProduct:
        # The last owner's own approval event becomes effective; no additional identical revision is created.
        set_audit_actor(self.db, self.actor)
        # An optional blank owner comment is absence; required rejection and override reasons remain enforced.
        reason = reason.strip() if reason and reason.strip() else None
        try:
            contract = self.authorization.contract(contract_id, lock=True)
            assigned = self._assignment(contract, product_id, override=override)
            require_resource_contribution(
                self.db,
                self.actor,
                assigned,
                CA.APPROVE if decision == "approved" else CA.REJECT,
            )
            if (
                key is None
                or expected_revision_id is None
                or (decision == "approved" and expected_scope_hash is None)
            ):
                raise HTTPException(
                    422,
                    "Revision decisions require expected_revision_id, idempotency_key and approval scope hash",
                )
            if (override or decision == "rejected") and not (reason or "").strip():
                raise HTTPException(422, "A decision reason is required")
            if policies is not None and (
                decision != "approved" or not (addendum_reason or "").strip()
            ):
                raise HTTPException(422, "Approval scope changes require a reason")
            if policies is None and addendum_reason is not None:
                raise HTTPException(422, "An addendum reason requires scope changes")
            digest = canonical_hash(
                {
                    "operation": decision,
                    "product_id": product_id,
                    "expected_revision_id": expected_revision_id,
                    "scope_hash": expected_scope_hash,
                    "reason": reason,
                    "override": override,
                    **(
                        {
                            "policies": policies.model_dump(mode="json"),
                            "addendum_reason": addendum_reason,
                        }
                        if policies is not None
                        else {}
                    ),
                }
            )
            replay = self._replay(contract, key, digest)
            if replay is not None:
                self.db.commit()
                return assigned
            current = self._latest(contract, expected_revision_id)
            if (
                contract.status not in {"proposed", "rejected"}
                or assigned.approval_status != "pending"
            ):
                raise HTTPException(409, "This approval is no longer pending")
            if current.revision_status == "draft":
                raise HTTPException(
                    409, "Commit the current draft addendum before approving"
                )
            proposal = self._proposal(current)
            scope = self._validated(contract, proposal)
            # Confirm the persisted baseline before applying the owner's staged restrictions.
            if (
                decision == "approved"
                and fingerprint(scope, product_id) != expected_scope_hash
            ):
                raise HTTPException(
                    409, "Approval fingerprint changed; refresh the product scope"
                )
            changed: set[int] = set()
            if policies is not None:
                proposal, scope, changed = self._scope_change(
                    contract, current, product_id, policies, addendum_reason or ""
                )
            bundle_products = {binding.data_product_id for binding in scope.bundles}
            included_products = {
                product for product, _asset in included_bundle_keys(scope.policies)
            }
            if (
                decision == "approved"
                and product_id in bundle_products - included_products
            ):
                raise HTTPException(
                    422,
                    "Approve at least one requested knowledge bundle or reject this product",
                )
            if decision == "approved" and not (
                effective_access(scope.policies) or included_products
            ):
                # A formal contract must grant some requested data; addenda may still record a complete exclusion.
                raise HTTPException(
                    422,
                    "Cannot approve a contract with no effective requested data; include at least one requested table and column",
                )
            actual = fingerprint(scope, product_id)
            self._reconsider(contract, scope)
            assigned.approval_status = decision
            assigned.approved_scope_hash = actual if decision == "approved" else None
            assigned.approval_comment = reason
            assigned.approved_or_rejected_at = datetime.now(UTC).replace(tzinfo=None)
            assigned.decision_actor_user_id = self.actor.id
            assigned.is_admin_override = override
            # The application disables autoflush; persist this decision before reloading every required approval.
            self.db.flush()
            approvals = self.authorization.assignments(contract, lock=True)
            final = all(
                row.approval_status == "approved"
                and row.approved_scope_hash == fingerprint(scope, pid)
                for pid, row in approvals.items()
            )
            row = self._append(
                contract,
                current,
                proposal,
                scope,
                event="approval" if decision == "approved" else "rejection",
                changed=changed,
                reason=addendum_reason
                if policies is not None and addendum_reason
                else reason or "Owner approval",
                key=key,
                digest=digest,
                approved=final,
            )
            assigned.decision_revision_id = row.id
            if final:
                contract.status = "approved"
                contract.effective_revision_id = row.id
                queue_deployment(contract, contains_bundles=bool(scope.bundles))
            elif any(item.approval_status == "rejected" for item in approvals.values()):
                contract.status = "rejected"
            else:
                contract.status = "proposed"
            self.db.commit()
            return assigned
        except IntegrityError:
            self.db.rollback()
            raise HTTPException(409, "Decision conflicted; refresh and retry") from None
        except (HTTPException, SQLAlchemyError):
            self.db.rollback()
            raise

    def amend_bundles(
        self, contract_id: int, data: BundleAmendmentRequest
    ) -> RevisionResponse:
        # Project the compact editor into the ordinary requester amendment and approval workflow.
        contract = self.authorization.contract(contract_id)
        if not policy.is_data_use_contract_requester(contract, self.actor):
            raise HTTPException(
                403, "Only the original consumer requester may submit an amendment"
            )
        current = self.revision(contract_id, data.expected_revision_id)
        proposal = self._proposal(current)
        proposal.policies.bundles = data.bundles
        proposal.change_summary = data.reason
        return self.amendment(
            contract_id,
            ConsumerAmendmentRequest(
                **proposal.model_dump(), idempotency_key=data.idempotency_key
            ),
            replace_policies=True,
        )

    def amendment(
        self,
        contract_id: int,
        data: ConsumerAmendmentRequest,
        *,
        replace_policies: bool = False,
    ) -> RevisionResponse:
        # Consumer amendments start a new requested baseline while approved and implemented pointers remain intact.
        set_audit_actor(self.db, self.actor)
        try:
            contract = self.authorization.contract(contract_id, lock=True)
            if not policy.is_data_use_contract_requester(contract, self.actor):
                raise HTTPException(
                    403, "Only the original consumer requester may submit an amendment"
                )
            require_resource_contribution(self.db, self.actor, contract, CA.NEW_VERSION)
            digest = canonical_hash(
                {
                    "operation": "consumer_amendment",
                    "request": data.model_dump(mode="json"),
                }
            )
            replay = self._replay(contract, data.idempotency_key, digest)
            if replay is not None:
                self.db.commit()
                return self.response(contract, replay, include_document=True)
            current = self._latest(contract, data.expected_revision_id)
            if contract.effective_revision_id is None or contract.status not in {
                "approved",
                "implemented",
            }:
                raise HTTPException(
                    409,
                    "An amendment requires an effective approved contract and no open review",
                )
            effective = self.revision(contract.id, contract.effective_revision_id)
            require_unchanged_revision_metadata(
                current.odcs_document, data.odcs_document
            )
            scope = self._validated(contract, data, replace_policies=replace_policies)
            before = snapshot(effective)
            if before.bundles != scope.bundles:
                # A release replacement is explicit and must use the authoritative current publication.
                changed_products = {
                    product
                    for product in {
                        b.data_product_id for b in [*before.bundles, *scope.bundles]
                    }
                    if [b for b in before.bundles if b.data_product_id == product]
                    != [b for b in scope.bundles if b.data_product_id == product]
                }
                approved_catalogue = requested_bundles(self.db, changed_products)
                if [
                    b for b in scope.bundles if b.data_product_id in changed_products
                ] != approved_catalogue:
                    raise HTTPException(
                        422,
                        "Bundle release changes must match the current published inventory",
                    )
            if {b.data_product_id for b in scope.bundles} - {
                product for product, _asset in included_bundle_keys(scope.policies)
            }:
                raise HTTPException(
                    422,
                    "Include at least one knowledge bundle for each requested unstructured product",
                )
            changed = {
                pid
                for pid in self.authorization.assignments(contract, lock=True)
                if fingerprint(before, pid) != fingerprint(scope, pid)
            }
            if not changed:
                raise HTTPException(
                    422, "The amendment contains no changed product obligations"
                )
            self._reconsider(contract, scope)
            if scope.bundles:
                # The new request can introduce previously excluded sensitive knowledge.
                contract.request_risk = calculate_request_risk(
                    data.bindings,
                    scope.policies,
                    product_classifications(self.db, contract),
                    scope.bundles,
                )
            contract.status = "proposed"
            row = self._append(
                contract,
                current,
                data,
                scope,
                event="requested",
                changed=changed,
                reason=data.change_summary,
                key=data.idempotency_key,
                digest=digest,
            )
            self.db.commit()
            return self.response(contract, row, include_document=True)
        except (HTTPException, SQLAlchemyError):
            self.db.rollback()
            raise
