"""Checked revision reads, validation and atomic draft snapshots over existing DUC persistence."""

from dataclasses import dataclass
from datetime import UTC

from fastapi import HTTPException
from pydantic import JsonValue, ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.audit.service import set_audit_actor
from app.authorization import policy
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contributions import require_resource_contribution
from app.data_use_contracts.bundle_scope import validate_bundle_decisions
from app.data_use_contracts.models import DataUseContract, DataUseContractRevision
from app.data_use_contracts.odcs_extension import (
    SCOPE_PROPERTY,
    VENDOR,
    effective_access,
    effective_bundles,
    validate_extension,
)
from app.data_use_contracts.odcs_metadata import require_unchanged_revision_metadata
from app.data_use_contracts.policies import AccessPolicies, Author
from app.data_use_contracts.policy_validation import (
    build_snapshot,
    invalid,
    proposal_snapshot,
    stored_policies,
    validate_policy_document,
)
from app.data_use_contracts.revision_diff import (
    compare_revisions,
    compare_scopes,
    snapshot,
)
from app.data_use_contracts.revision_runtime import RevisionRuntime
from app.data_use_contracts.revision_schemas import (
    AccessPolicyDocument,
    CommittedAddendumChange,
    DraftRevisionRequest,
    PolicyValidationRequest,
    ProposedRevision,
    RevisionComparison,
    RevisionPage,
    RevisionResponse,
    ScopeSnapshot,
    TableBinding,
    ValidationResult,
)
from app.data_use_contracts.revisions import append_revision, canonical_hash
from app.data_use_contracts.scope_authorization import ContractScopeAuthorizationService
from app.data_use_contracts.semantic_validation import validate_marketplace_extension
from app.users.model import User


@dataclass(frozen=True)
class DraftResult:
    # HTTP can distinguish a newly appended snapshot from an idempotent receipt without deciding authority.
    revision: RevisionResponse
    created: bool


class RevisionService:
    def __init__(
        self, db: Session, actor: User, runtime: RevisionRuntime | None = None
    ) -> None:
        # Service entry points, including non-HTTP callers, share the same identity and ownership checks.
        self.db, self.actor, self.runtime = (
            db,
            actor,
            runtime or RevisionRuntime(validator=None),
        )
        self.authorization = ContractScopeAuthorizationService(db, actor)

    def revision(self, contract_id: int, revision_id: int) -> DataUseContractRevision:
        # A revision ID from another DUC cannot be smuggled into a comparison or pointer response.
        self.authorization.contract(contract_id)
        query = select(DataUseContractRevision).where(
            DataUseContractRevision.id == revision_id,
            DataUseContractRevision.data_use_contract_id == contract_id,
        )
        if self.authorization.has_current_lock(contract_id):
            # Parent/effective evidence committed while a writer waited must use the same current-read boundary.
            query = query.with_for_update()
        row = self.db.scalar(query)
        if row is None:
            raise HTTPException(404, "Revision not found for this Data Use Contract")
        return row

    def response(
        self,
        contract: DataUseContract,
        row: DataUseContractRevision,
        *,
        include_document: bool = False,
    ) -> RevisionResponse:
        # Validation receipts describe the captured event, not a fresh claim about historical content.
        metadata = row.request_context.get("revision_request")
        metadata = metadata if isinstance(metadata, dict) else {}
        parent = (
            self.revision(contract.id, row.parent_revision_id)
            if row.parent_revision_id is not None
            else None
        )
        comparison = compare_revisions(parent, row)
        bindings = metadata.get("bindings")
        validation = metadata.get("validation")
        scope = snapshot(row) if include_document else None
        requested_bundles = []
        if scope is not None and scope.bundles:
            requested = self.db.scalar(
                select(DataUseContractRevision)
                .where(
                    DataUseContractRevision.data_use_contract_id == contract.id,
                    DataUseContractRevision.revision_type == "requested",
                    DataUseContractRevision.revision_number <= row.revision_number,
                )
                .order_by(DataUseContractRevision.revision_number.desc())
                .limit(1)
            )
            requested_bundles = snapshot(requested).policies.bundles
        return RevisionResponse(
            committed_changes=[
                CommittedAddendumChange(
                    **change.model_dump(mode="json"), resulting_revision_id=row.id
                )
                for change in AccessPolicies.model_validate(row.addendums).changes
            ],
            id=row.id,
            revision_number=row.revision_number,
            parent_revision_id=row.parent_revision_id,
            revision_type=row.revision_type,
            revision_status=row.revision_status,
            author=Author(
                user_id=row.created_by_user_id, agent_id=row.created_by_agent_id
            ),
            created_at=row.created_at.replace(tzinfo=UTC),
            submitted_at=row.submitted_at.replace(tzinfo=UTC)
            if row.submitted_at
            else None,
            approved_at=row.approved_at.replace(tzinfo=UTC)
            if row.approved_at
            else None,
            validation_status="valid"
            if isinstance(validation, dict) and validation.get("valid") is True
            else "not_validated",
            is_current=contract.current_revision_id == row.id,
            is_effective=contract.effective_revision_id == row.id,
            change_summary=row.change_summary,
            content_hash=row.content_hash,
            odcs_api_version=row.odcs_api_version,
            product_changes=comparison.products,
            comparison_complete=comparison.complete,
            odcs_document=row.odcs_document if include_document else None,
            odcs_yaml=row.odcs_yaml if include_document else None,
            policies=scope.policies if scope else None,
            bundles=scope.bundles if scope else [],
            requester_bundle_decisions=requested_bundles,
            bindings=[TableBinding.model_validate(item) for item in bindings]
            if include_document and isinstance(bindings, list)
            else None,
        )

    def list(self, contract_id: int, offset: int, limit: int) -> RevisionPage:
        # Validate bounds outside HTTP too; historical contracts simply have an empty revision page.
        if offset < 0 or not 1 <= limit <= 100:
            raise HTTPException(
                422, "Use nonnegative offset and a limit between 1 and 100"
            )
        contract = self.authorization.contract(contract_id)
        query = select(DataUseContractRevision).where(
            DataUseContractRevision.data_use_contract_id == contract_id
        )
        total = self.db.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = self.db.scalars(
            query.order_by(DataUseContractRevision.revision_number.desc())
            .offset(offset)
            .limit(limit)
        )
        return RevisionPage(
            items=[self.response(contract, row) for row in rows],
            total=total,
            offset=offset,
            limit=limit,
        )

    def detail(
        self, contract_id: int, revision_id: int, include_document: bool
    ) -> RevisionResponse:
        # The complete ODCS document is opt-in, while revision metadata remains a small typed response.
        contract = self.authorization.contract(contract_id)
        return self.response(
            contract,
            self.revision(contract_id, revision_id),
            include_document=include_document,
        )

    def pointer(
        self, contract_id: int, effective: bool, include_document: bool
    ) -> RevisionResponse:
        # Missing effective approval is explicit; current content never substitutes for approved terms.
        contract = self.authorization.contract(contract_id)
        identity = (
            contract.effective_revision_id
            if effective
            else contract.current_revision_id
        )
        if identity is None:
            raise HTTPException(
                404,
                "No effective approved revision"
                if effective
                else "No current revision",
            )
        row = self.revision(contract_id, identity)
        if effective and row.revision_status != "approved":
            raise HTTPException(
                409, "The effective revision does not contain an approved snapshot"
            )
        return self.response(contract, row, include_document=include_document)

    def document(
        self, contract_id: int, revision_id: int | None
    ) -> dict[str, JsonValue]:
        # Return the untouched standard document, without Marketplace envelopes or renamed fields.
        row = (
            self.revision(contract_id, revision_id)
            if revision_id is not None
            else self.revision(contract_id, self.pointer(contract_id, False, False).id)
        )
        return row.odcs_document

    def compare(self, contract_id: int, from_id: int, to_id: int) -> RevisionComparison:
        # Historical comparisons use stored snapshots only and do not read today's Asset metadata.
        return compare_revisions(
            self.revision(contract_id, from_id), self.revision(contract_id, to_id)
        )

    def _current(
        self, contract: DataUseContract, expected: int | None
    ) -> DataUseContractRevision | None:
        # A locking read observes the latest commit even under MySQL REPEATABLE READ.
        current = self.db.scalar(
            select(DataUseContractRevision)
            .where(DataUseContractRevision.data_use_contract_id == contract.id)
            .order_by(DataUseContractRevision.revision_number.desc())
            .limit(1)
            .with_for_update()
        )
        self._eligible(contract, current)
        actual = current.id if current else None
        if actual != contract.current_revision_id or actual != expected:
            raise HTTPException(
                409,
                "Stale current revision; refresh the contract before proposing changes",
            )
        return current

    def _eligible(
        self, contract: DataUseContract, current: DataUseContractRevision | None
    ) -> None:
        # Reject unassigned actors before validating any owner-supplied catalogue references.
        # A waiting draft must observe decisions committed while it waited for the contract lock.
        assignments = self.authorization.assignments(contract, lock=True)
        if current is None:
            allowed = (
                policy.is_data_use_contract_requester(contract, self.actor)
                and contract.status == "proposed"
                and all(
                    row.approval_status == "pending" for row in assignments.values()
                )
            )
        else:
            # Addendum validation admits administrators without granting them owner approval authority.
            allowed = contract.status != "implemented" and any(
                policy.can_edit_data_use_contract_scope(row, self.actor)
                and (
                    row.approval_status == "pending"
                    or (
                        contract.status == "proposed"
                        and row.approval_status == "approved"
                    )
                )
                for row in assignments.values()
            )
        if not allowed:
            raise HTTPException(
                403,
                "This actor has no permission to draft changes to this contract scope",
            )

        if (
            current is not None
            and current.odcs_api_version == "v3.2.0"
            and current.revision_status == "draft"
            and current.revision_type == "addendum"
            and current.created_by_user_id != self.actor.id
        ):
            # A consolidated commit must not silently absorb another owner's uncommitted addendum.
            raise HTTPException(
                409,
                "The current addendum draft must be committed by its author before another owner starts a draft",
            )

    def _validate(
        self,
        contract: DataUseContract,
        current: DataUseContractRevision | None,
        proposal: ProposedRevision,
    ) -> tuple[ScopeSnapshot, set[int], ValidationResult]:
        # Official and Marketplace validation are distinct, and both are required before persistence.
        self._eligible(contract, current)
        if current is not None:
            require_unchanged_revision_metadata(
                current.odcs_document, proposal.odcs_document
            )
        if self.runtime.validator is None:
            raise HTTPException(
                503,
                "Official ODCS validation is unavailable; revisions cannot be accepted",
            )
        issues = self.runtime.validator.validate(
            proposal.odcs_document, proposal.odcs_api_version
        )
        if issues:
            raise HTTPException(422, detail=[issue.model_dump() for issue in issues])
        proposed = proposal_snapshot(proposal)
        changed = self.authorization.require_scope(
            contract, current, snapshot(current), proposed, lock=True
        )
        validated = build_snapshot(self.db, self.actor, proposal)
        portable = (
            # Draft callers supply reviewed decisions; the server recomputes their derived access allowlist below.
            validate_extension(
                proposal.odcs_document, proposal.policies, check_effective=False
            )
            if proposal.odcs_api_version == "v3.2.0"
            else None
        )
        result = self._policy_validation(contract, proposal.policies)
        if portable is not None:
            # Apply trusted parameter defaults to both copies after checking that the submitted policies agreed.
            portable.policies = proposal.policies
            portable.effective_access = effective_access(proposal.policies)
            portable.effective_bundles = effective_bundles(portable)
            entries = proposal.odcs_document.get("customProperties")
            assert isinstance(entries, list)
            for entry in entries:
                if (
                    isinstance(entry, dict)
                    and entry.get("vendor") == VENDOR
                    and entry.get("property") == SCOPE_PROPERTY
                ):
                    entry["value"] = portable.model_dump(mode="json")
        validate_marketplace_extension(self.db, contract, proposal, result.previews)
        if current is not None:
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
            if requested is None or not snapshot(requested).bindings_complete:
                raise HTTPException(
                    422, "Original consumer scope lacks validated Asset bindings"
                )
            self.authorization.require_requested_boundary(snapshot(requested), proposed)
        result.official_status = "valid"
        result.schema_reference, result.schema_sha256 = self.runtime.validator.pin_for(
            proposal.odcs_api_version
        )
        return validated, changed, result

    def _policy_validation(
        self, contract: DataUseContract, policies: AccessPolicyDocument
    ) -> ValidationResult:
        # Output type declarations are checked against trusted policy configuration, not owner assertions.
        if policies.target == "source_system":
            from app.data_use_contracts.native_types import (
                load_column_attributes,
                load_columns,
                resolve_column_metadata,
            )

            # Only masked columns require the reviewed string input type.
            assets = load_columns(
                self.db,
                (
                    item.column_asset_id
                    for item in policies.columns
                    if item.action == "mask"
                ),
            )
            attributes = load_column_attributes(self.db, assets)

            for column in policies.columns:
                if column.action == "mask":
                    asset = assets.get(column.column_asset_id)
                    if (
                        asset is None
                        or resolve_column_metadata(asset, attributes)[1] != "string"
                    ):
                        raise invalid(
                            "MASKING_COMPATIBILITY",
                            "policies.columns",
                            "The reviewed redaction profile requires a string input column",
                        )
        for column in policies.columns:
            if column.action == "mask":
                definition = self.runtime.masks.get(
                    (
                        column.masking_policy_id or "",
                        column.masking_policy_version or "",
                    )
                )
                if (
                    definition is None
                    or definition.output_type != column.expected_output_type
                ):
                    raise invalid(
                        "MASKING_CONFIGURATION",
                        "policies.columns",
                        "Use an approved policy/version and its declared output type",
                    )
        for column in policies.columns:
            if column.action == "mask":
                definition = self.runtime.masks.get(
                    (
                        column.masking_policy_id or "",
                        column.masking_policy_version or "",
                    )
                )
                assert definition is not None
                try:
                    column.parameters = definition.parameters.model_validate(
                        column.parameters
                    ).model_dump(mode="json")
                except ValidationError:
                    raise invalid(
                        "MASKING_PARAMETERS",
                        "policies.columns.parameters",
                        "Parameters do not match the approved masking policy schema",
                    ) from None
        previews = validate_policy_document(
            self.db, contract, policies, self.actor, self.runtime.parameter_schemas
        )
        return ValidationResult(
            valid=True,
            official_status="not_run",
            marketplace_status="valid",
            previews=previews,
        )

    def validate(
        self, contract_id: int, proposal: ProposedRevision
    ) -> ValidationResult:
        # The request transaction holds the same contract lock as draft creation but performs no writes.
        proposal = ProposedRevision.model_validate(proposal.model_dump(mode="json"))
        contract = self.authorization.contract(contract_id, lock=True)
        current = self._current(contract, proposal.expected_revision_id)
        return self._validate(contract, current, proposal)[2]

    def validate_policy(
        self, contract_id: int, data: PolicyValidationRequest
    ) -> ValidationResult:
        # Policy-only checks retain the current document and bindings, preventing hidden ODCS edits.
        data = PolicyValidationRequest.model_validate(data.model_dump(mode="json"))
        contract = self.authorization.contract(contract_id, lock=True)
        current = self._current(contract, data.expected_revision_id)
        self._eligible(contract, current)
        if current is None:
            raise HTTPException(
                422,
                "Capture a validated initial ODCS draft before validating policy changes",
            )
        before = snapshot(current)
        after = before.model_copy(deep=True)
        after.policies = data.policies
        self.authorization.require_scope(contract, current, before, after, lock=True)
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
        if requested is None or not snapshot(requested).bindings_complete:
            raise HTTPException(
                422, "Original request requires validated Asset bindings"
            )
        # Every filter or projected column must remain inside the current bound document projection.
        members = {
            (table.data_product_id, table.table_asset_id): {
                column.column_asset_id for column in table.columns
            }
            for table in before.tables
        }
        if any(
            (table.data_product_id, table.table_asset_id) not in members
            for table in data.policies.tables
        ):
            raise invalid(
                "POLICY_BINDING",
                "policies.tables",
                "Table decision must reference a requested bound table",
            )
        if any(
            column.column_asset_id
            not in members.get((column.data_product_id, column.table_asset_id), set())
            for column in data.policies.columns
        ) or any(
            not set(row.referenced_column_asset_ids)
            <= members.get((row.data_product_id, row.table_asset_id), set())
            for row in data.policies.row_filters
        ):
            raise invalid(
                "POLICY_BINDING",
                "policies",
                "Policy columns must be part of the bound ODCS projection",
            )
        validate_bundle_decisions(before.bundles, data.policies)
        result = self._policy_validation(contract, data.policies)
        self.authorization.require_requested_boundary(snapshot(requested), after)
        return result

    def draft(self, contract_id: int, data: DraftRevisionRequest) -> DraftResult:
        # The contract lock serializes both revision allocation and idempotency receipt lookup.
        data = DraftRevisionRequest.model_validate(data.model_dump(mode="json"))
        set_audit_actor(self.db, self.actor)
        try:
            contract = self.authorization.contract(contract_id, lock=True)
            digest = canonical_hash(data.model_dump(mode="json"))
            replay = self.db.scalar(
                select(DataUseContractRevision)
                .where(
                    DataUseContractRevision.data_use_contract_id == contract_id,
                    DataUseContractRevision.created_by_user_id == self.actor.id,
                    DataUseContractRevision.request_context["revision_request"][
                        "key"
                    ].as_string()
                    == str(data.idempotency_key),
                )
                .with_for_update()
            )
            if replay is not None:
                metadata = replay.request_context.get("revision_request")
                if (
                    not isinstance(metadata, dict)
                    or metadata.get("payload_hash") != digest
                ):
                    raise HTTPException(
                        409, "Idempotency key was already used for a different request"
                    )
                parent = (
                    self.revision(contract_id, replay.parent_revision_id)
                    if replay.parent_revision_id
                    else None
                )
                self._eligible(contract, parent)
                self.authorization.require_scope(
                    contract, parent, snapshot(parent), snapshot(replay), lock=True
                )
                require_resource_contribution(
                    self.db, self.actor, contract, CA.NEW_VERSION
                )
                self.db.commit()
                return DraftResult(
                    self.response(contract, replay, include_document=True), False
                )
            current = self._current(contract, data.expected_revision_id)
            scope, changed, validation = self._validate(contract, current, data)
            require_resource_contribution(self.db, self.actor, contract, CA.NEW_VERSION)
            products, shared = compare_scopes(
                snapshot(current),
                scope,
                Author(user_id=self.actor.id),
                data.change_summary,
            )
            if current is not None and not products and not shared:
                # An unchanged proposal creates no new event; approval events remain outside Task 2.
                self.db.commit()
                return DraftResult(
                    self.response(contract, current, include_document=True), False
                )
            policies = stored_policies(
                scope.policies,
                Author(user_id=self.actor.id),
                data.change_summary,
                AccessPolicies.model_validate(current.addendums)
                if current
                else AccessPolicies(),
                changed,
                scope.tables,
            )
            row = append_revision(
                self.db,
                contract_id,
                revision_type="requested" if current is None else "addendum",
                parent_revision_id=current.id if current else None,
                revision_status="draft",
                odcs_api_version=data.odcs_api_version,
                odcs_document=data.odcs_document,
                policies=policies,
                author=Author(user_id=self.actor.id),
                change_summary=data.change_summary,
                masks=self.runtime.parameter_schemas,
                request_metadata={
                    "key": str(data.idempotency_key),
                    "payload_hash": digest,
                    "validation": validation.model_dump(mode="json"),
                    "scope_snapshot": scope.model_dump(mode="json"),
                    "bindings": [
                        binding.model_dump(mode="json") for binding in data.bindings
                    ],
                },
            )
            self.db.commit()
            return DraftResult(
                self.response(contract, row, include_document=True), True
            )
        except HTTPException:
            self.db.rollback()
            raise
        except IntegrityError:
            self.db.rollback()
            raise HTTPException(
                409, "Revision could not be saved; refresh and retry"
            ) from None
        except SQLAlchemyError:
            self.db.rollback()
            raise
