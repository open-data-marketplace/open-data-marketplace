"""Seed checked consumer requests and independent owner decisions after the reference catalogue."""

from __future__ import annotations

import argparse
import copy
import json
from collections import Counter
from dataclasses import dataclass, replace
from datetime import date
from typing import Literal, cast
from uuid import NAMESPACE_URL, UUID, uuid5

import yaml
from fastapi import HTTPException
from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.core.config import application_environment
from app.core.database.migrations import require_current_revision
from app.core.database.session import SessionLocal
from app.data_products.model import DataProduct
from app.data_use_contracts import service
from app.data_use_contracts.filter_predicates import FilterComparison
from app.data_use_contracts.models import (
    DataUseContract,
    DataUseContractDataProduct,
    DataUseContractRevision,
)
from app.data_use_contracts.native_types import column_metadata
from app.data_use_contracts.odcs_extension import (
    SCOPE_PROPERTY,
    VENDOR,
    ContractScope,
    custom_value,
)
from app.data_use_contracts.owner_workflow import (
    ConsumerAmendmentRequest,
    OwnerAddendumRequest,
    OwnerWorkflow,
    fingerprint,
)
from app.data_use_contracts.physical_locations import resolve_location
from app.data_use_contracts.policy_validation import (
    build_snapshot,
    validate_policy_document,
)
from app.data_use_contracts.requested_scope import RequestedTable, requested_tables
from app.data_use_contracts.revision_diff import snapshot
from app.data_use_contracts.revision_runtime import get_revision_runtime
from app.data_use_contracts.revision_schemas import (
    AccessPolicyDocument,
    ProductConditions,
    ProposedRevision,
    RowFilterPolicy,
)
from app.data_use_contracts.revisions import canonical_hash
from app.data_use_contracts.semantic_validation import validate_marketplace_extension
from app.domains.model import Domain
from app.source_systems.sync_service import SessionFactory
from app.use_cases.model import UseCase, UseCaseActivity
from app.users.model import User
from scripts.reference_catalog import COUNTRIES

SEED_NAMESPACE = "marketplace/data-use-contract-odcs/v1"
START_DATE = date(2026, 11, 1)
END_DATE = date(2027, 10, 31)
Action = Literal[
    "exclude",
    "exclude_table",
    "mask",
    "filter",
    "include",
    "approve",
    "reject",
    "amend",
]


@dataclass(frozen=True)
class Candidate:
    # A candidate carries authoritative catalogue objects, never reconstructed or invented physical names.
    product: DataProduct
    owner: User
    case: UseCase
    requester: User
    tables: tuple[RequestedTable, ...]
    logical_types: dict[int, str]
    domain_name: str
    consumers: tuple[tuple[UseCase, User], ...] = ()


@dataclass(frozen=True)
class Step:
    # Explicit ordered events make expected immutable history reviewable and repeatable.
    product_index: int
    action: Action


@dataclass(frozen=True)
class Scenario:
    key: str
    purpose: str
    products: tuple[Candidate, ...]
    steps: tuple[Step, ...]
    status: Literal["approved", "proposed", "rejected"] = "approved"


def seed_key(scenario: str, event: str = "submission") -> UUID:
    # Native actor-bound submission/event receipts provide stable identity without a seed-only schema.
    return uuid5(NAMESPACE_URL, f"{SEED_NAMESPACE}/{scenario}/{event}")


def eligible_products(
    db: Session,
) -> tuple[list[Candidate], list[dict[str, JsonValue]]]:
    # Published status alone is insufficient: require a validated current release and resolvable consumer scope.
    selected: list[Candidate] = []
    excluded: list[dict[str, JsonValue]] = []
    domains = {domain.id: domain.name for domain in db.scalars(select(Domain))}
    products = sorted(
        db.scalars(select(DataProduct)),
        key=lambda p: (
            domains[p.domain_id],
            p.name,
            p.environment,
            p.major_version,
            p.id,
        ),
    )
    for product in products:
        reason = ""
        if product.status != "published":
            reason = f"Lifecycle {product.status} is not Published"
        elif (
            not product.current_published_version
            or product.current_published_release is None
        ):
            reason = "No current immutable published release"
        elif (
            product.current_published_release.validation_report.get("valid") is not True
            or not product.current_published_release.declaration_yaml
        ):
            reason = "Current release lacks validated stored declaration evidence"
        owner = db.get(User, product.data_product_owner_id)
        if not reason and (
            owner is None or owner.is_disabled or not product.ownership_acknowledged
        ):
            reason = "Accountable owner is missing, disabled or unacknowledged"
        cases = list(
            db.scalars(
                select(UseCase)
                .where(
                    UseCase.domain_id == product.domain_id, UseCase.status == "active"
                )
                .order_by(UseCase.name, UseCase.id)
            )
        )
        case = next(
            (
                case
                for case in cases
                if (requester := db.get(User, case.use_case_owner_id)) is not None
                and not requester.is_disabled
            ),
            None,
        )
        if not reason and case is None:
            reason = "No existing active Use Case with an enabled requester in this Data Domain"
        tables: list[RequestedTable] = []
        logical_types: dict[int, str] = {}
        if not reason:
            try:
                tables = requested_tables(db, {product.id})
                for table in tables:
                    source = table.table.source_system
                    if source is None or not source.is_active:
                        raise RuntimeError(
                            f"Table {table.table.id} has no active Source System"
                        )
                    resolve_location(table.table, source)
                    for column in table.columns:
                        logical_types[column.id] = column_metadata(db, column)[1]
                        resolve_location(column, source)
            except HTTPException as error:
                reason = f"Requested scope is unsupported: {error.detail}"
            except RuntimeError as error:
                reason = str(error)
        if reason:
            excluded.append(
                {"data_product_id": product.id, "name": product.name, "reason": reason}
            )
            continue
        assert owner is not None and case is not None
        requester = db.get(User, case.use_case_owner_id)
        assert requester is not None
        selected.append(
            Candidate(
                product,
                owner,
                case,
                requester,
                tuple(tables),
                logical_types,
                domains[product.domain_id],
                tuple(
                    (consumer_case, consumer)
                    for consumer_case in cases
                    if (consumer := db.get(User, consumer_case.use_case_owner_id))
                    is not None
                    and not consumer.is_disabled
                ),
            )
        )
    return selected, excluded


def build_scenarios(candidates: list[Candidate]) -> tuple[Scenario, ...]:
    # Country names sort ahead of baseline domains; keep all thirty original receipts bound to their original selection.
    country_names = {country.name for country in COUNTRIES}
    country_candidates = [c for c in candidates if c.domain_name in country_names]
    candidates = [c for c in candidates if c.domain_name not in country_names]
    # Prefer independent owners/domains and different sources without assuming numeric identities or fixture names.
    if not candidates:
        raise RuntimeError(
            "No ODCS-eligible Published Products; inspect the eligibility report and publish valid requestable metadata through the normal workflow."
        )
    primary = candidates[0]
    others = sorted(
        (c for c in candidates if c.owner.id != primary.owner.id),
        key=lambda c: (
            c.product.domain_id == primary.product.domain_id,
            c.tables[0].table.source_system_id
            == primary.tables[0].table.source_system_id,
            c.domain_name,
            c.product.name,
            c.product.id,
        ),
    )
    if not others:
        raise RuntimeError(
            "At least two independently owned ODCS-eligible Published Products are required; no ownership or publication was changed."
        )
    pair = (primary, others[0])
    # Every policy example needs existing strings/tables; no fallback data or mask identifiers are invented.
    maskable = [
        c
        for c in candidates
        if any(kind == "string" for kind in c.logical_types.values())
    ]
    multi_table = next((c for c in candidates if len(c.tables) > 1), None)
    if not maskable or multi_table is None:
        raise RuntimeError(
            "Seed coverage requires an eligible string column for redact/1 and an eligible Product with multiple tables for whole-table exclusion."
        )
    mask = maskable[0]
    mask_two = maskable[-2 % len(maskable)]
    # Main multi-owner scenarios use only policies supported by both selected products.
    pair = (
        mask,
        min(
            (c for c in candidates if c.owner.id != mask.owner.id),
            key=lambda c: (
                c.product.domain_id == mask.product.domain_id,
                c.tables[0].table.source_system_id
                == mask.tables[0].table.source_system_id,
                c.domain_name,
                c.product.name,
                c.product.id,
            ),
        ),
    )

    def scenario(
        key: str,
        purpose: str,
        products: tuple[Candidate, ...],
        actions: tuple[tuple[int, Action], ...],
        status: Literal["approved", "proposed", "rejected"] = "approved",
    ) -> Scenario:
        # Keep each scenario's business purpose separate from its immutable receipt identity.
        return Scenario(
            key, purpose, products, tuple(Step(*action) for action in actions), status
        )

    original = (
        scenario(
            "single-standard-a",
            "Governed operational reporting using the agreed requested projection",
            (primary,),
            ((0, "approve"),),
        ),
        scenario(
            "single-standard-b",
            "Periodic domain performance monitoring with unchanged owner-approved scope",
            (candidates[-1],),
            ((0, "approve"),),
        ),
        scenario(
            "exclude-column",
            "Data minimisation for analytical reporting",
            (candidates[1 % len(candidates)],),
            ((0, "exclude"), (0, "approve")),
        ),
        scenario(
            "exclude-table",
            "Limit reporting to the necessary source tables",
            (multi_table,),
            ((0, "exclude_table"), (0, "approve")),
        ),
        scenario(
            "mask-column",
            "Protect identifying text before analytical consumption",
            (mask,),
            ((0, "mask"), (0, "approve")),
        ),
        scenario(
            "mask-and-minimise",
            "Minimise the reporting projection and redact identifying text",
            (mask_two,),
            ((0, "exclude"), (0, "mask"), (0, "approve")),
        ),
        scenario(
            "row-filter-a",
            "Restrict reporting to records with populated qualifying attributes",
            (candidates[2 % len(candidates)],),
            ((0, "filter"), (0, "approve")),
        ),
        scenario(
            "row-filter-b",
            "Review only source records carrying the required analytical context",
            (candidates[3 % len(candidates)],),
            ((0, "filter"), (0, "approve")),
        ),
        scenario(
            "multi-independent",
            "Combine independently governed domain outputs for operational risk monitoring",
            pair,
            (
                (0, "exclude"),
                (0, "approve"),
                (1, "filter"),
                (1, "exclude"),
                (1, "approve"),
            ),
        ),
        scenario(
            "multi-restricted",
            "Cross-domain reporting with redaction and independent row restrictions",
            pair,
            ((0, "mask"), (0, "approve"), (1, "filter"), (1, "approve")),
        ),
        scenario(
            "multi-standard",
            "Cross-domain financial and service performance review",
            pair,
            ((0, "approve"), (1, "approve")),
        ),
        scenario(
            "multiple-addendums",
            "Iteratively refine the minimum approved analytical projection",
            (mask,),
            (
                (0, "exclude"),
                (0, "include"),
                (0, "mask"),
                (0, "filter"),
                (0, "approve"),
            ),
        ),
        scenario(
            "pending-owner",
            "Await independent review of a proposed cross-domain reporting scope",
            pair,
            ((0, "exclude"), (0, "approve"), (1, "filter")),
            "proposed",
        ),
        scenario(
            "owner-rejected",
            "Review a reporting request whose retained context is insufficient",
            (primary,),
            ((0, "exclude"), (0, "reject")),
            "rejected",
        ),
        scenario(
            "pending-amendment",
            "Retain approved reporting terms while a narrower usage purpose is reviewed",
            pair,
            ((0, "approve"), (1, "approve"), (0, "amend")),
            "proposed",
        ),
    )
    return (
        *original,
        *additional_scenarios(candidates, original),
        *country_scenarios(country_candidates),
    )


def country_scenarios(candidates: list[Candidate]) -> tuple[Scenario, ...]:
    # Only the existing Published country Product is requestable; Build and Design remain undisclosed.
    if not candidates:
        return ()
    result: list[Scenario] = []
    for country in COUNTRIES:
        matches = [c for c in candidates if c.domain_name == country.name]
        if len(matches) != 1:
            raise RuntimeError(
                f"{country.name} requires exactly one ODCS-eligible Published Product; found {len(matches)}."
            )
        selected = matches[0]
        if not any(kind == "string" for kind in selected.logical_types.values()):
            raise RuntimeError(
                f"{country.name} requires a redact-compatible string column."
            )
        # Distinct existing consumer scenarios retain their own accountable requesters.
        consumers = tuple(
            replace(selected, case=case, requester=requester)
            for case, requester in selected.consumers[:3]
        )
        approved, proposed, rejected = (
            consumers[index % len(consumers)] if consumers else selected
            for index in range(3)
        )
        result.extend(
            (
                Scenario(
                    f"country-{country.key}-approved",
                    f"Monitor {country.emphasis} using the reviewed {country.product_names[0]} projection with personal text redacted; reconcile daily reporting observations before consumer delivery",
                    (approved,),
                    (Step(0, "mask"), Step(0, "approve")),
                ),
                Scenario(
                    f"country-{country.key}-proposed",
                    f"Review a reduced {country.name} exception-analysis projection for {proposed.case.name}, excluding unnecessary source attributes and confirming reporting cut-off expectations",
                    (proposed,),
                    (Step(0, "exclude"),),
                    "proposed",
                ),
                Scenario(
                    f"country-{country.key}-rejected",
                    f"Assess an unapproved secondary use of {country.name} {country.emphasis} outside the agreed servicing purpose",
                    (rejected,),
                    (Step(0, "reject"),),
                    "rejected",
                ),
            )
        )
    return tuple(result)


def additional_scenarios(
    candidates: list[Candidate], original: tuple[Scenario, ...]
) -> tuple[Scenario, ...]:
    # Keep the original receipt identities and histories while adding broader catalogue usage.
    customer = next(
        (c for c in candidates if c.product.name == "Customer 360 Profile"),
        next((c for c in candidates if c.domain_name == "Customer"), candidates[0]),
    )
    used_ids = {c.product.id for plan in original for c in plan.products}
    unused = [
        c for c in candidates if c.product.id not in used_ids | {customer.product.id}
    ]
    # An available unused Product stays discoverable without a demo Contract attached.
    reserved_id = unused[-1].product.id if unused else None
    pool = sorted(
        (
            c
            for c in candidates
            if c.product.id not in {reserved_id, customer.product.id}
        ),
        key=lambda c: c.product.id in used_ids,
    )
    expanded: list[Scenario] = []
    next_product = 0
    for index in range(12):
        # Four distinct consumer purposes deliberately reuse the Customer Product.
        if index % 3 == 0:
            selected = customer
        else:
            selected = pool[next_product % len(pool)]
            next_product += 1
        expanded.append(
            Scenario(
                f"expanded-approved-{index + 1:02}",
                f"Approved reporting example {index + 1}: {selected.product.name}",
                (selected,),
                (Step(0, "approve"),),
            )
        )
    # Additional pending and rejected requests use further Products when the catalogue allows it.
    pending, amendment, rejected = (
        pool[(next_product + offset) % len(pool)] for offset in range(3)
    )
    expanded.extend(
        (
            Scenario(
                "expanded-pending-owner",
                "Await owner review of the requested reporting scope",
                (pending,),
                (),
                "proposed",
            ),
            Scenario(
                "expanded-pending-amendment",
                "Review narrower usage terms while retaining the approved declaration",
                (amendment,),
                (Step(0, "approve"), Step(0, "amend")),
                "proposed",
            ),
            Scenario(
                "expanded-owner-rejected",
                "Decline a reporting purpose that does not justify the requested scope",
                (rejected,),
                (Step(0, "reject"),),
                "rejected",
            ),
        )
    )
    return tuple(expanded)


def activity_scopes(
    db: Session, scenarios: tuple[Scenario, ...]
) -> dict[str, tuple[int, ...]]:
    # Resolve available Activities before writing any contract so a missing scope stops the whole seed.
    parents = {scenario.products[0].case.id for scenario in scenarios}
    by_case: dict[int, list[int]] = {}
    for case_id, activity_id in db.execute(
        select(UseCaseActivity.use_case_id, UseCaseActivity.id)
        .where(UseCaseActivity.use_case_id.in_(parents))
        .order_by(UseCaseActivity.id)
    ):
        by_case.setdefault(case_id, []).append(activity_id)
    if missing := sorted(parents - by_case.keys()):
        raise RuntimeError(
            f"Use Cases {missing} have no Activities. Run scripts.seed_reference_data first."
        )
    return {
        scenario.key: tuple(by_case[scenario.products[0].case.id])
        for scenario in scenarios
    }


def request_data(scenario: Scenario, activity_id: int) -> service.DataUseContractCreate:
    # Reuse existing active Use Cases and their owners rather than creating artificial consumer identities.
    first = scenario.products[0]
    return service.DataUseContractCreate(
        use_case_activity_id=activity_id,
        data_product_ids=[c.product.id for c in scenario.products],
        purpose=f"{first.case.name}: {scenario.purpose}.",
        justification="Synthetic governed-consumption demonstration. "
        + scenario.purpose
        + ". Use only the recorded source-qualified tables and columns; owner restrictions apply before consumption.",
        start_date=START_DATE,
        end_date=END_DATE,
    )


def current_revision(db: Session, contract: DataUseContract) -> DataUseContractRevision:
    # Read authoritative pointers after services commit; never infer Published/approved optimistically.
    db.refresh(contract)
    if contract.current_revision_id is None:
        raise RuntimeError(f"DUC {contract.id} has no current revision")
    return db.get_one(DataUseContractRevision, contract.current_revision_id)


def proposal_for(
    row: DataUseContractRevision, policies: AccessPolicyDocument
) -> ProposedRevision:
    # Amend the portable extension using the existing typed contract; initial documents always come from production generation.
    metadata = row.request_context["revision_request"]
    assert isinstance(metadata, dict)
    document = copy.deepcopy(row.odcs_document)
    extension = ContractScope.model_validate(custom_value(document, SCOPE_PROPERTY))
    extension.policies = policies
    entries = document["customProperties"]
    assert isinstance(entries, list)
    for entry in entries:
        if (
            isinstance(entry, dict)
            and entry.get("vendor") == VENDOR
            and entry.get("property") == SCOPE_PROPERTY
        ):
            entry["value"] = extension.model_dump(mode="json")
    return ProposedRevision.model_validate(
        {
            "expected_revision_id": row.id,
            "odcs_api_version": row.odcs_api_version,
            "odcs_document": document,
            "bindings": metadata["bindings"],
            "policies": policies.model_dump(mode="json"),
            "change_summary": "Review updated analytical usage restrictions",
        }
    )


def policy_change(
    db: Session, scenario: Scenario, row: DataUseContractRevision, step: Step
) -> tuple[AccessPolicyDocument, str]:
    # Owner requests contain the entire current policy snapshot but change exactly one assigned Product.
    candidate = scenario.products[step.product_index]
    policies = snapshot(row).policies.model_copy(deep=True)
    names = {
        c.id: c.external_qualified_name or c.name
        for t in candidate.tables
        for c in t.columns
    }
    columns = sorted(
        (c for c in policies.columns if c.data_product_id == candidate.product.id),
        key=lambda c: (
            candidate.logical_types[c.column_asset_id] == "string",
            names[c.column_asset_id],
            c.column_asset_id,
        ),
    )
    if step.action == "filter":
        column = columns[0]
        column_name = next(
            c.name
            for t in candidate.tables
            for c in t.columns
            if c.id == column.column_asset_id
        )
        reason = f"Only records with populated {column_name} are relevant to the analytical purpose."
        policies.row_filters.append(
            RowFilterPolicy(
                filter_id=seed_key(scenario.key, f"filter-{step.product_index}"),
                data_product_id=candidate.product.id,
                table_asset_id=column.table_asset_id,
                predicate=FilterComparison(
                    op="is_not_null", column_asset_id=column.column_asset_id
                ),
                referenced_column_asset_ids=[column.column_asset_id],
                reason=reason,
            )
        )
        return policies, reason
    if step.action == "exclude_table":
        table = min(
            candidate.tables, key=lambda t: t.table.external_qualified_name or ""
        )
        columns = [c for c in columns if c.table_asset_id == table.table.id]
        reason = f"The entire {table.table.name} table is outside the approved reporting purpose."
    else:
        if step.action == "mask":
            columns = [
                c
                for c in columns
                if candidate.logical_types[c.column_asset_id] == "string"
                and c.action != "exclude"
            ]
            if not columns:
                raise RuntimeError(
                    f"DUC {row.data_use_contract_id}, Product {candidate.product.id}: no included string column supports redact/1"
                )
            reason = "Identifying text must be redacted before consumption; no arbitrary masking expression is allowed."
        elif step.action == "include":
            columns = [c for c in columns if c.action == "exclude"]
            reason = "The previously excluded attribute is necessary for the revised analytical projection."
        else:
            reason = "This source attribute is unnecessary for the approved analytical purpose."
        columns = columns[:1]
    for column in columns:
        column.action = (
            "exclude"
            if step.action == "exclude_table"
            else cast(Literal["include", "exclude", "mask"], step.action)
        )
        column.reason = reason
        if column.action == "mask":
            column.masking_policy_id, column.masking_policy_version = "redact", "1"
            column.parameters = {"replacement": "[REDACTED]"}
            column.expected_output_type = "string"
        else:
            column.masking_policy_id = column.masking_policy_version = (
                column.expected_output_type
            ) = None
            column.parameters = {}
    return policies, reason


def execute_step(
    db: Session, scenario: Scenario, contract: DataUseContract, index: int, step: Step
) -> None:
    # All writes go through the same owner/requester services used by REST; those services own event transactions.
    candidate = scenario.products[step.product_index]
    row = current_revision(db, contract)
    actor = candidate.requester if step.action == "amend" else candidate.owner
    flow = OwnerWorkflow(db, actor, get_revision_runtime())
    key = seed_key(scenario.key, f"event-{index}")
    if step.action in {"approve", "reject"}:
        scope = flow.scope(contract.id, candidate.product.id)
        flow.decision(
            contract.id,
            candidate.product.id,
            expected_revision_id=scope.revision_id,
            expected_scope_hash=scope.scope_hash,
            key=key,
            decision="approved" if step.action == "approve" else "rejected",
            reason="Reviewed the exact Product projection and recorded usage restrictions."
            if step.action == "approve"
            else "The proposed reporting purpose does not justify the remaining requested attributes.",
        )
    elif step.action == "amend":
        policies = snapshot(row).policies.model_copy(deep=True)
        policies.product_conditions.append(
            ProductConditions(
                data_product_id=candidate.product.id,
                conditions=[
                    "Use this Product only for aggregated analytical reporting; review the narrower purpose before adopting these terms."
                ],
            )
        )
        proposal = proposal_for(row, policies)
        # No row filters change in this amendment, so existing typed filter previews remain valid.
        flow.amendment(
            contract.id,
            ConsumerAmendmentRequest(**proposal.model_dump(), idempotency_key=key),
        )
    else:
        policies, reason = policy_change(db, scenario, row, step)
        flow.addendum(
            contract.id,
            candidate.product.id,
            OwnerAddendumRequest(
                expected_revision_id=row.id,
                idempotency_key=key,
                policies=policies,
                reason=reason,
            ),
        )


def verify_scenario(
    db: Session, scenario: Scenario, contract: DataUseContract
) -> dict[str, JsonValue]:
    # A completed seed is checked read-only on every rerun; partial or manually changed histories are never repaired silently.
    rows = list(
        db.scalars(
            select(DataUseContractRevision)
            .where(DataUseContractRevision.data_use_contract_id == contract.id)
            .order_by(DataUseContractRevision.revision_number)
        )
    )
    expected_types = [
        "requested",
        *[
            "approval"
            if s.action == "approve"
            else "rejection"
            if s.action == "reject"
            else "requested"
            if s.action == "amend"
            else "addendum"
            for s in scenario.steps
        ],
    ]
    if [
        r.revision_type for r in rows
    ] != expected_types or contract.status != scenario.status:
        raise RuntimeError(
            f"DUC {contract.id} ({scenario.key}) has partial or changed seed history; expected {expected_types}, found {[r.revision_type for r in rows]} / {contract.status}. Preserve history and reconcile explicitly."
        )
    runtime = get_revision_runtime()
    assert runtime.validator is not None
    actor = scenario.products[0].requester
    previous: int | None = None
    for number, row in enumerate(rows, 1):
        try:
            if row.revision_number != number or row.parent_revision_id != previous:
                raise RuntimeError("Invalid revision ancestry")
            if row.odcs_api_version != "v3.2.0" or row.odcs_document.get(
                "version"
            ) != str(number):
                raise RuntimeError("Seed ODCS version differs from the pinned revision")
            metadata = row.request_context.get("revision_request")
            if not isinstance(metadata, dict) or metadata.get(
                "submission_key" if number == 1 else "key"
            ) != str(
                seed_key(
                    scenario.key, "submission" if number == 1 else f"event-{number - 2}"
                )
            ):
                raise RuntimeError(
                    "Native seed event receipt differs; preserve manually authored history"
                )
            if (
                row.revision_status not in {"committed", "approved"}
                or row.submitted_at is None
            ):
                raise RuntimeError("Unresolved or unsubmitted historical revision")
            if runtime.validator.validate(row.odcs_document, row.odcs_api_version):
                raise RuntimeError("Official ODCS validation failed")
            if (
                row.odcs_yaml is None
                or yaml.safe_load(row.odcs_yaml) != row.odcs_document
            ):
                raise RuntimeError("Stored YAML does not match immutable document")
            if row.content_hash != canonical_hash(
                {
                    "odcs_api_version": row.odcs_api_version,
                    "odcs_document": row.odcs_document,
                    "addendums": row.addendums,
                }
            ):
                raise RuntimeError("Immutable content hash differs")
            captured = snapshot(row)
            proposal = proposal_for(row, captured.policies)
            # Historical metadata stays intact; these public validators check real bindings and access policy definitions.
            build_snapshot(db, actor, proposal)
            previews = validate_policy_document(
                db, contract, captured.policies, actor, runtime.parameter_schemas
            )
            validate_marketplace_extension(db, contract, proposal, previews)
            expected_actor = (
                actor.id
                if number == 1
                else scenario.products[
                    scenario.steps[number - 2].product_index
                ].requester.id
                if scenario.steps[number - 2].action == "amend"
                else scenario.products[
                    scenario.steps[number - 2].product_index
                ].owner.id
            )
            if (
                row.created_by_user_id != expected_actor
                or row.created_by_agent_id is not None
            ):
                raise RuntimeError(
                    "Revision author does not match the accountable actor"
                )
            previous = row.id
        except (HTTPException, RuntimeError) as error:
            detail = error.detail if isinstance(error, HTTPException) else str(error)
            locations = [table.canonical_location for table in snapshot(row).tables]
            raise RuntimeError(
                f"DUC {contract.id} ({scenario.key}), revision {number}, Products {[c.product.id for c in scenario.products]}: {detail}"
                f"; canonical table locations: {locations}"
            ) from None
    assignments = list(
        db.scalars(
            select(DataUseContractDataProduct).where(
                DataUseContractDataProduct.data_use_contract_id == contract.id
            )
        )
    )
    expected = {c.product.id: c.owner.id for c in scenario.products}
    if {a.data_product_id: a.data_product_owner_id for a in assignments} != expected:
        raise RuntimeError(
            f"DUC {contract.id} approval assignments conflict with current accountable owners"
        )
    current = rows[-1]
    if contract.current_revision_id != current.id:
        raise RuntimeError(
            f"DUC {contract.id} current pointer is not the last immutable event"
        )
    expected_decisions = {c.product.id: "pending" for c in scenario.products}
    for step in scenario.steps:
        product_id = scenario.products[step.product_index].product.id
        expected_decisions[product_id] = (
            "approved"
            if step.action == "approve"
            else "rejected"
            if step.action == "reject"
            else "pending"
        )
    if {
        a.data_product_id: a.approval_status for a in assignments
    } != expected_decisions:
        raise RuntimeError(
            f"DUC {contract.id} owner decisions differ from the completed scenario"
        )
    if contract.implemented_revision_id is not None:
        raise RuntimeError(f"DUC {contract.id} must remain unimplemented")
    if scenario.status == "approved" or any(
        step.action == "amend" for step in scenario.steps
    ):
        effective = (
            db.get(DataUseContractRevision, contract.effective_revision_id)
            if contract.effective_revision_id
            else None
        )
        if (
            effective is None
            or effective.revision_status != "approved"
            or effective.odcs_document.get("status") != "active"
        ):
            raise RuntimeError(
                f"DUC {contract.id} lacks a validated effective approved revision"
            )
        if scenario.status == "approved" and effective.id != current.id:
            raise RuntimeError(
                f"DUC {contract.id} effective pointer is not the final approval"
            )
    elif contract.effective_revision_id is not None:
        raise RuntimeError(f"DUC {contract.id} has unexpected effective evidence")
    for assignment in assignments:
        if (
            assignment.approval_status == "approved"
            and assignment.approved_scope_hash
            != fingerprint(snapshot(current), assignment.data_product_id)
        ):
            raise RuntimeError(
                f"DUC {contract.id}, Product {assignment.data_product_id}: approval fingerprint changed"
            )
    if scenario.status == "approved" and any(
        a.approval_status != "approved" for a in assignments
    ):
        raise RuntimeError(f"DUC {contract.id} finality conflicts with owner decisions")
    policies = snapshot(current).policies
    excluded_tables = sum(
        all(
            c.action == "exclude"
            for c in policies.columns
            if c.data_product_id == table.data_product_id
            and c.table_asset_id == table.table_asset_id
        )
        for table in snapshot(current).tables
    )
    return {
        "key": scenario.key,
        "contract_id": contract.id,
        "current_revision_id": current.id,
        "requester_username": scenario.products[0].requester.username,
        "status": contract.status,
        "effective_revision_id": contract.effective_revision_id,
        "revisions": len(rows),
        "addendums": sum(r.revision_type == "addendum" for r in rows),
        "excluded_tables": excluded_tables,
        "excluded_columns": sum(c.action == "exclude" for c in policies.columns),
        "masked_columns": sum(c.action == "mask" for c in policies.columns),
        "row_filters": len(policies.row_filters),
    }


def run_seed(
    *, database_name: str, factory: SessionFactory = SessionLocal
) -> dict[str, JsonValue]:
    # Database acknowledgement and production protection apply equally to standalone and integrated invocations.
    if application_environment() == "PRODUCTION":
        raise RuntimeError("ODCS demonstration seeds cannot run in production")
    with factory() as db:
        bind = db.get_bind()
        if bind.engine.url.database != database_name:
            raise RuntimeError(
                "Development database acknowledgement does not match the configured database"
            )
        candidates, excluded = eligible_products(db)
        try:
            missing_countries = {country.name for country in COUNTRIES} - {
                candidate.domain_name for candidate in candidates
            }
            if missing_countries:
                raise RuntimeError(
                    "Missing ODCS-eligible country Products: "
                    + ", ".join(sorted(missing_countries))
                )
            scenarios = build_scenarios(candidates)
        except RuntimeError as error:
            raise RuntimeError(
                f"{error} Eligibility: {json.dumps(excluded, sort_keys=True)}"
            ) from None
        scopes = activity_scopes(db, scenarios)
        report: list[dict[str, JsonValue]] = []
        created = 0
        # Preflight every stable receipt before new writes, so inconsistent existing histories fail without creating replacements.
        existing: dict[str, DataUseContract] = {}
        verified: dict[str, dict[str, JsonValue]] = {}
        for scenario in scenarios:
            matches = list(
                db.scalars(
                    select(DataUseContractRevision).where(
                        DataUseContractRevision.revision_number == 1,
                        DataUseContractRevision.request_context["revision_request"][
                            "submission_key"
                        ].as_string()
                        == str(seed_key(scenario.key)),
                    )
                )
            )
            if len(matches) > 1:
                raise RuntimeError(
                    f"Multiple native submission receipts for {scenario.key}; reconcile explicitly"
                )
            if matches:
                contract = db.get_one(DataUseContract, matches[0].data_use_contract_id)
                metadata = matches[0].request_context["revision_request"]
                if (
                    contract.use_case_id != scenario.products[0].case.id
                    or not isinstance(metadata, dict)
                    or metadata.get("submission_payload_hash")
                    != canonical_hash(
                        request_data(
                            scenario, contract.use_case_activity_id
                        ).model_dump(mode="json")
                    )
                    or contract.requested_by_user_id
                    != scenario.products[0].requester.id
                    or any(
                        getattr(contract, field) != value
                        for field, value in request_data(
                            scenario, contract.use_case_activity_id
                        )
                        .model_dump(exclude={"data_product_ids"})
                        .items()
                    )
                ):
                    raise RuntimeError(
                        f"DUC {contract.id} ({scenario.key}) has changed prerequisites or manually edited seed terms; no history was rewritten"
                    )
                verified[scenario.key] = verify_scenario(db, scenario, contract)
                existing[scenario.key] = contract
        db.rollback()
        for scenario in scenarios:
            contract = existing.get(scenario.key)
            if contract is None:
                # Spread requests across the Activities already seeded for the selected parent.
                available = scopes[scenario.key]
                activity_id = available[seed_key(scenario.key).int % len(available)]
                contract = service.create_data_use_contract(
                    request_data(scenario, activity_id),
                    db,
                    scenario.products[0].requester,
                    request_key=seed_key(scenario.key),
                )
                for index, step in enumerate(scenario.steps):
                    execute_step(db, scenario, contract, index, step)
                created += 1
            report.append(
                verified[scenario.key]
                if scenario.key in verified
                else verify_scenario(db, scenario, contract)
            )
        # Reports count final active projections; original Include policies remain preserved in each first revision.
        totals = {
            key: sum(cast(int, item[key]) for item in report)
            for key in (
                "revisions",
                "addendums",
                "excluded_tables",
                "excluded_columns",
                "masked_columns",
                "row_filters",
            )
        }
        statuses = Counter(str(item["status"]) for item in report)
        return {
            "seed": SEED_NAMESPACE,
            "database": database_name,
            "created": created,
            "preserved": len(scenarios) - created,
            "contracts": len(scenarios),
            "approved": statuses["approved"],
            "proposed": statuses["proposed"],
            "rejected": statuses["rejected"],
            "initial_documents": len(scenarios),
            "final_approved_documents": sum(
                item["effective_revision_id"] is not None for item in report
            ),
            "published_products": cast(
                JsonValue, sorted({c.product.id for s in scenarios for c in s.products})
            ),
            "owners": cast(
                JsonValue, sorted({c.owner.id for s in scenarios for c in s.products})
            ),
            "odcs_api_version": "v3.2.0",
            "validation_failures": 0,
            **totals,
            "scenarios": cast(JsonValue, report),
            "ineligible_products": cast(JsonValue, excluded),
        }


def main() -> None:
    # Match the existing development seed CLI rather than adding configuration or authentication paths.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--development-database", required=True)
    parser.add_argument("--confirm", action="store_true")
    args = parser.parse_args()
    if not args.confirm:
        raise SystemExit(
            "Re-run with --confirm to write deterministic ODCS demonstration contracts"
        )
    try:
        require_current_revision()
        result = run_seed(database_name=args.development_database)
    except (RuntimeError, HTTPException) as error:
        raise SystemExit(
            f"ODCS seed stopped: {error.detail if isinstance(error, HTTPException) else error}"
        ) from None
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
