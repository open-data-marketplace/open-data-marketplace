"""Typed provenance over the existing receipt store; no tool payload archive or parallel store."""

import hashlib
import json
from datetime import datetime
from typing import Literal, cast

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app.data_issues.schemas import SubjectType
from app.data_management_maturity.definitions import KpiKey
from app.data_management_maturity.metric_catalogue import MetricId
from app.investigations.contracts import NumericClaim
from app.mcp.navigation import ResourceReference
from app.users.model import User


class Selectors(BaseModel):
    """Only bounded, non-secret selectors can survive in a provenance record."""

    model_config = ConfigDict(extra="forbid")
    domain_ids: list[int] | None = Field(default=None, max_length=100)
    domain_scope: Literal["direct", "descendants"] | None = None
    include_enterprise_shared: bool | None = None
    include_unassigned: bool | None = None
    metric_id: MetricId | None = None
    kpi_key: KpiKey | None = None
    population: Literal["numerator", "denominator"] | None = None
    asset_id: int | None = Field(default=None, gt=0)
    history_days: int | None = Field(default=None, ge=1, le=90)
    include_history: bool | None = None
    include_checks: bool | None = None
    include_coverage: bool | None = None
    include_issues: bool | None = None
    data_asset_id: int | None = Field(default=None, gt=0)
    data_quality_check_id: int | None = Field(default=None, gt=0)
    data_issue_id: int | None = Field(default=None, gt=0)
    data_domain_id: int | None = Field(default=None, gt=0)
    offset: int | None = Field(default=None, ge=0)
    limit: int | None = Field(default=None, ge=1, le=50)
    latest_outcome: Literal["pass", "warn", "fail", "error", "not_evaluated"] | None = (
        None
    )
    severity: Literal["low", "medium", "high", "critical"] | None = None
    status: (
        Literal["NEW", "TRIAGE", "PLANNED", "IN_PROGRESS", "VERIFICATION", "CLOSED"]
        | None
    ) = None
    subject_type: SubjectType | None = None
    subject_id: int | None = Field(default=None, gt=0)

    @field_validator("domain_ids")
    @classmethod
    def normalized_domains(cls, values: list[int] | None) -> list[int] | None:
        # Equivalent root selections produce stable provenance without storing raw arguments.
        if values is not None and any(value <= 0 for value in values):
            raise ValueError("Invalid analytical scope")
        return sorted(set(values)) if values is not None else None


class Provenance(BaseModel):
    """Versioned metadata lives inside InvestigationEvidence.payload, preserving public contracts."""

    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    source_tool: str = Field(max_length=80)
    classification: Literal[
        "retrieved_fact", "authoritative_calculation", "agent_interpretation"
    ]
    selectors: Selectors = Field(default_factory=Selectors)
    produced_entities: list[ResourceReference] = Field(
        default_factory=list, max_length=100
    )
    definition_id: str | None = Field(default=None, max_length=100)
    definition_version: str | None = Field(default=None, max_length=80)
    observed_at: datetime
    completeness: Literal["complete", "partial", "unknown"]
    selector_fingerprint: str | None = Field(default=None, max_length=64)
    entity_refs_complete: bool = True
    coverage_scope: Literal["supporting_evidence_only"] = "supporting_evidence_only"
    parent_evidence_refs: list[str] = Field(default_factory=list, max_length=8)
    same_snapshot: Literal[False] = False
    parent_relationship: Literal["supporting_evidence", "selected_entity"] = (
        "supporting_evidence"
    )


NavigationTool = Literal[
    "data_quality_get_asset",
    "data_quality_list_checks",
    "data_quality_get_check_history",
    "data_issue_search",
    "data_issue_get",
]
Interpretation = Literal[
    "potential_quality_impact", "governance_follow_up", "cross_domain_comparison"
]


def legacy_provenance(
    capability: str, payload: dict, observed_at: datetime
) -> Provenance | None:
    """Annotate newly captured checked receipts; never manufacture provenance for old history."""
    from app.mcp.navigation import reference

    if capability == "shared_metric":
        from app.data_management_maturity.metric_measurement import SharedMetricResult

        result = SharedMetricResult.model_validate(payload["result"])
        return Provenance(
            source_tool="data_management_get_metric",
            classification="authoritative_calculation",
            selectors=Selectors(
                metric_id=result.metric_id,
                domain_ids=result.resolved_domain_ids,
                include_enterprise_shared=result.include_enterprise_shared,
                include_unassigned=result.include_unassigned,
            ),
            definition_id=result.metric_id,
            definition_version=result.definition_version,
            observed_at=result.evaluated_at,
            completeness=result.completeness,
        )
    if capability == "data_issue":
        from app.data_issues.schemas import IssueDetail

        issue = IssueDetail.model_validate(payload["block"])
        return Provenance(
            source_tool="data_issue_add_comment"
            if "comment" in payload
            else "data_issue_get",
            classification="retrieved_fact",
            selectors=Selectors(data_issue_id=issue.id),
            produced_entities=[reference("data_issue", issue.id)],
            observed_at=observed_at,
            completeness="complete",
        )
    if capability == "maturity_records":
        from app.data_management_maturity.schemas import DrilldownPage

        page = DrilldownPage.model_validate(payload["page"])
        return Provenance(
            source_tool="data_management_list_maturity_records",
            classification="authoritative_calculation",
            selectors=Selectors(
                kpi_key=page.definition.key,
                population=page.population,
                domain_ids=page.applied_scope.resolved_domain_ids,
            ),
            produced_entities=[
                reference(page.definition.entity_type, row.id) for row in page.records
            ],
            definition_id=page.definition.key,
            definition_version=page.definition.definition_version,
            observed_at=observed_at,
            completeness="complete"
            if page.page == 1 and len(page.records) == page.total
            else "partial",
        )
    if capability == "maturity_explanation":
        from app.data_management_maturity.assistant_schemas import ExplanationBlock

        saved = ExplanationBlock.model_validate(payload["block"]).data
        return Provenance(
            source_tool="data_management_analyze_maturity_record",
            classification="authoritative_calculation",
            selectors=Selectors(
                kpi_key=saved.definition.key,
                domain_ids=saved.applied_scope.resolved_domain_ids,
            ),
            produced_entities=[
                reference(saved.entity.entity_type, saved.entity.entity_id)
            ],
            definition_id=saved.definition.key,
            definition_version=saved.definition.definition_version,
            observed_at=observed_at,
            completeness="partial"
            if saved.evidence_pagination.has_more or saved.evidence_pagination.offset
            else "complete",
        )
    if capability == "shared_metric_records":
        from app.data_management_maturity.metric_measurement import (
            SharedMetricRecordPage,
        )

        page = SharedMetricRecordPage.model_validate(payload["block"])
        entity = {
            "data_product": "data_product",
            "cde": "critical_data_element",
            "use_case": "use_case",
        }[page.metric_id.split(".")[0]]
        return Provenance(
            source_tool="data_management_get_metric",
            classification="authoritative_calculation",
            selectors=Selectors(
                metric_id=page.metric_id,
                population="numerator",
                domain_ids=page.resolved_domain_ids,
                include_enterprise_shared=page.include_enterprise_shared,
                include_unassigned=page.include_unassigned,
                offset=page.offset,
                limit=page.limit,
            ),
            produced_entities=[
                reference(entity, row.entity_id) for row in page.records
            ],
            definition_id=page.metric_id,
            definition_version=page.definition_version,
            observed_at=page.evaluated_at,
            completeness="complete"
            if page.offset == 0 and not page.has_more
            else "partial",
        )
    return None


def _navigation_read(
    db: Session, actor: User, tool: NavigationTool, selectors: Selectors
):
    """Capture and replay use the same checked services; no caller-provided result is trusted."""
    from app.mcp import navigation
    from app.mcp.asset_quality import AssetQualityInput, read_asset_quality

    operations = {
        "data_quality_get_asset": (AssetQualityInput, read_asset_quality),
        "data_quality_list_checks": (
            navigation.QualityChecksInput,
            navigation.list_checks,
        ),
        "data_quality_get_check_history": (
            navigation.QualityHistoryInput,
            navigation.check_history,
        ),
        "data_issue_search": (navigation.IssueSearchInput, navigation.search_issues),
        "data_issue_get": (navigation.IssueGetInput, navigation.get_issue),
    }
    if tool not in operations:
        raise HTTPException(422, "Unsupported observation capability")
    model, operation = operations[tool]
    request = model.model_validate(selectors.model_dump(exclude_none=True))
    return operation(db, actor, request)


def _digest(result: BaseModel) -> str:
    """A bounded response fingerprint detects changed observations without retaining raw facts/text."""
    values = result.model_dump(mode="json")
    values["evidence"].pop("observed_at", None)
    return hashlib.sha256(
        json.dumps(values, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def capture_navigation(
    kind: str,
    conversation_id: str,
    owner_id: int,
    tool: NavigationTool,
    selectors: Selectors,
    *,
    parents: list[str] | None = None,
) -> str:
    """Preserve the existing receipt-only API for established navigation consumers."""
    _, evidence_id = capture_navigation_result(
        kind, conversation_id, owner_id, tool, selectors, parents=parents
    )
    return evidence_id


def capture_navigation_result(
    kind: str,
    conversation_id: str,
    owner_id: int,
    tool: NavigationTool,
    selectors: Selectors,
    *,
    parents: list[str] | None = None,
) -> tuple[BaseModel, str]:
    """Store safe source metadata and a fingerprint in the existing owner-bound receipt store."""
    from app.investigations import service
    from app.mcp.asset_quality import AssetQualityEvidence

    with service.SessionLocal() as db:
        actor = db.get(User, owner_id)
        if actor is None or actor.is_disabled:
            raise HTTPException(404, "Evidence not found")
        result = _navigation_read(db, actor, tool, selectors)
        # Retain the validated effective defaults; free-text search is never stored.
        selectors = Selectors.model_validate(
            {
                key: value
                for key, value in result.evidence.arguments.items()
                if key != "query"
            }
        )
        expected = {
            (entity, value)
            for entity, value in (
                ("data_asset", selectors.data_asset_id),
                ("data_asset", selectors.asset_id),
                ("data_quality_check", selectors.data_quality_check_id),
                ("data_issue", selectors.data_issue_id),
                ("data_domain", selectors.data_domain_id),
            )
            if value is not None
        }
        for parent in parents or []:
            receipt = service.evidence(kind, conversation_id, parent, owner_id)
            previous = (
                Provenance.model_validate(receipt.payload["provenance"])
                if "provenance" in receipt.payload
                else None
            )
            if previous is None or not expected.intersection(
                (
                    {"asset": "data_asset", "domain": "data_domain"}.get(
                        ref.entity_type, ref.entity_type
                    ),
                    ref.entity_id,
                )
                for ref in previous.produced_entities
            ):
                raise HTTPException(422, "Parent does not produce the selected entity")
        metadata = Provenance(
            source_tool=tool,
            # Preserve the scorer's definition identity/version alongside the replay fingerprint.
            classification="authoritative_calculation"
            if isinstance(result, AssetQualityEvidence)
            else "retrieved_fact",
            definition_id="data_quality.scoring.calculate_asset_quality"
            if isinstance(result, AssetQualityEvidence)
            else None,
            definition_version=result.policy.policy_version
            if isinstance(result, AssetQualityEvidence)
            else None,
            selectors=selectors,
            selector_fingerprint=hashlib.sha256(
                selectors.model_dump_json().encode()
            ).hexdigest(),
            produced_entities=result.evidence.references[:100],
            entity_refs_complete=len(result.evidence.references) <= 100,
            observed_at=result.evidence.observed_at,
            completeness="complete"
            if result.complete
            and result.content_complete
            and len(result.evidence.references) <= 100
            else "partial",
            parent_evidence_refs=parents or [],
            parent_relationship="selected_entity",
        )
    evidence_id, _ = service._save_evidence(
        kind,
        conversation_id,
        owner_id,
        "navigation_observation",
        {
            "kind": "navigation_observation",
            "provenance": metadata.model_dump(mode="json"),
            "snapshot_hash": _digest(result),
        },
        parent_evidence_refs=tuple(parents or []),
    )
    return result, evidence_id


def reauthorize_navigation(db: Session, actor: User, payload: dict) -> str:
    """Current resource authorization and snapshot equality are required before disclosure."""
    metadata = Provenance.model_validate(payload["provenance"])
    if metadata.source_tool not in {
        "data_quality_get_asset",
        "data_quality_list_checks",
        "data_quality_get_check_history",
        "data_issue_search",
        "data_issue_get",
    }:
        raise HTTPException(404, "Evidence not found")
    result = _navigation_read(
        db, actor, cast(NavigationTool, metadata.source_tool), metadata.selectors
    )
    if _digest(result) != payload["snapshot_hash"]:
        raise HTTPException(409, "Evidence changed; refresh this investigation")
    return "Checked source identities and completeness are current; raw tool payloads were not stored."


def compose(
    kind: str,
    conversation_id: str,
    owner_id: int,
    parents: list[str],
    *,
    comparison: NumericClaim | None = None,
    interpretation: Interpretation | None = None,
) -> str:
    """Combine authorized receipts; scope/definition mismatches never become silent metric substitutions."""
    from app.investigations import service

    if not 1 <= len(parents) <= 8 or len(set(parents)) != len(parents):
        raise HTTPException(422, "Invalid evidence composition")
    receipts = [
        service.evidence(kind, conversation_id, reference, owner_id)
        for reference in parents
    ]
    metadata = [
        Provenance.model_validate(receipt.payload["provenance"])
        if "provenance" in receipt.payload
        else None
        for receipt in receipts
    ]
    # Old receipts retain their observed semantics: unknown metadata is never backfilled as complete.
    complete = all(
        item is not None and item.completeness == "complete" for item in metadata
    )
    sources = [item for item in metadata if item is not None]
    definitions: dict[str, set[str | None]] = {}
    for item in sources:
        if item.definition_id:
            definitions.setdefault(item.definition_id, set()).add(
                item.definition_version
            )
    if any(len(versions) > 1 for versions in definitions.values()):
        raise HTTPException(422, "Incompatible evidence definitions")
    value = None
    if comparison is not None:
        value = validate_comparison(receipts, comparison)
    # Mixed root selections are retained as partial supporting evidence, never an exhaustive joined population.
    same_scope = (
        len(
            {
                (item.selectors.model_dump_json(), item.selector_fingerprint)
                for item in sources
            }
        )
        <= 1
    )
    entities = {
        (ref.entity_type, ref.entity_id): ref
        for item in sources
        for ref in item.produced_entities
    }
    provenance = Provenance(
        source_tool="investigations.compose",
        classification="agent_interpretation"
        if interpretation
        else "authoritative_calculation"
        if comparison
        else "retrieved_fact",
        produced_entities=list(entities.values())[:100],
        entity_refs_complete=len(entities) <= 100,
        observed_at=service.now(),
        completeness="complete"
        if complete and same_scope and len(entities) <= 100
        else "partial",
        parent_evidence_refs=parents,
    )
    payload = {
        "kind": "composed_evidence",
        "provenance": provenance.model_dump(mode="json"),
        "comparison": comparison.model_dump(mode="json") if comparison else None,
        "comparison_result": value,
        "interpretation_code": interpretation,
    }
    evidence_id, _ = service._save_evidence(
        kind,
        conversation_id,
        owner_id,
        "composed_evidence",
        payload,
        parent_evidence_refs=tuple(parents),
    )
    return evidence_id


def reauthorize_references(db: Session, actor: User, metadata: Provenance) -> None:
    """An enterprise metric grant does not authorize private Term identities in a CDE page."""
    from app.business_terms.service import readable_term
    from app.critical_data_elements.model import CriticalDataElement

    for ref in metadata.produced_entities:
        if ref.entity_type == "critical_data_element":
            cde = db.get(CriticalDataElement, ref.entity_id)
            if cde is None:
                raise HTTPException(404, "Evidence not found")
            readable_term(db, cde.business_term_id, actor)


def validate_comparison(parents, claim: NumericClaim) -> bool:
    """Use the existing exact arithmetic only after validating parent identities and definitions."""
    from app.data_management_maturity.metric_measurement import SharedMetricResult
    from app.investigations import service

    by_id = {parent.evidence_id: parent for parent in parents}
    right_id = claim.right_evidence_id or claim.evidence_id
    if claim.evidence_id not in by_id or right_id not in by_id:
        raise HTTPException(422, "Comparison must use supporting evidence")
    chosen = [by_id[claim.evidence_id], by_id[right_id]]
    if any(parent.source_capability != "shared_metric" for parent in chosen):
        raise HTTPException(422, "Comparison requires checked shared metrics")
    if (claim.left_key == "percentage") != (claim.right_key == "percentage"):
        raise HTTPException(422, "Incompatible comparison units")
    metrics = [
        SharedMetricResult.model_validate(parent.payload["result"]) for parent in chosen
    ]
    if (
        len(
            {
                (metric.metric_id, metric.definition_version, metric.unit)
                for metric in metrics
            }
        )
        != 1
    ):
        raise HTTPException(422, "Incompatible evidence definitions")
    return service.validate_claim(claim, *metrics)


def _analysis_contract(tool: str):
    """Reuse actual MCP input models and checked services, not copied signatures or calculations."""
    from app.data_management_maturity import analysis
    from app.data_management_maturity import service as maturity
    from app.data_management_maturity.advanced import (
        get_maturity_responsibility_context,
    )
    from app.data_management_maturity.advanced_schemas import ResponsibilitiesRequest
    from app.mcp import data_quality_insights as quality
    from app.mcp.maturity_schemas import (
        GetGovernanceContextInput,
        MaturityOverviewInput,
    )

    operations = {
        "data_management_get_maturity": (MaturityOverviewInput, maturity.get_overview),
        "data_management_get_responsibilities": (
            ResponsibilitiesRequest,
            get_maturity_responsibility_context,
        ),
        "cde_list_product_quality_gaps": (
            quality.CDEWithoutChecksInput,
            quality.get_cdes_without_quality_checks,
        ),
        "data_product_list_quality_gaps": (
            quality.ProductsWithoutCoverageInput,
            quality.get_data_products_without_quality_coverage,
        ),
        "data_product_list_low_quality": (
            quality.ProductsWithLowQualityInput,
            quality.get_data_products_with_low_quality,
        ),
        "source_system_list_quality_gaps": (
            quality.SourceSystemsWithoutChecksInput,
            quality.get_source_systems_without_quality_checks,
        ),
        "use_case_list_quality_risks": (
            quality.UseCasesAtQualityRiskInput,
            quality.get_use_cases_at_quality_risk,
        ),
        "data_management_get_governance_context": (
            GetGovernanceContextInput,
            analysis.get_governance_context,
        ),
    }
    if tool not in operations:
        raise HTTPException(422, "Unsupported observation capability")
    return operations[tool]


def _analysis_digest(result: BaseModel) -> str:
    """Ignore query timing metadata, while retaining names, status, counts and completeness."""
    values = result.model_dump(mode="json", exclude={"evaluation"})
    return hashlib.sha256(
        json.dumps(values, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def capture_analysis(
    kind: str,
    conversation_id: str,
    owner_id: int,
    tool: str,
    read_input: BaseModel,
    result: BaseModel,
) -> str:
    """Fingerprint a checked quality/context result; persist only allowlisted typed selectors and IDs."""
    from app.data_management_maturity.advanced_schemas import ResponsibilitiesResponse
    from app.data_management_maturity.schemas import GovernanceContext, Overview
    from app.investigations import service
    from app.mcp.catalog import ACTIVE_REFERENCE_ROLES
    from app.mcp.data_quality_insights import DataQualityInsightPage
    from app.mcp.navigation import reference

    model, _operation = _analysis_contract(tool)
    request = model.model_validate(read_input.model_dump(exclude={"scope"}))
    refs = []
    if isinstance(result, GovernanceContext):
        refs = [reference(result.entity.entity_type, result.entity.entity_id)]
        complete = bool(result.sections) and all(
            not section.pagination.has_more and section.pagination.offset == 0
            for section in result.sections
        )
    elif isinstance(result, Overview):
        refs = [
            reference("data_domain", row.attribution.domain_id)
            for row in result.rows
            if row.attribution.domain_id is not None
        ]
        complete = True
    elif isinstance(result, ResponsibilitiesResponse):
        refs = [
            reference(row.entity.entity_type, row.entity.entity_id)
            for row in result.records
        ]
        complete = not any(row.assignments_truncated for row in result.records)
    elif isinstance(result, DataQualityInsightPage):
        for item in result.items:
            refs.append(reference(item.entity_type, item.entity_id))
            for role in ACTIVE_REFERENCE_ROLES[tool]:
                refs.extend(
                    reference(ref.entity_type, ref.entity_id)
                    for ref in getattr(item, role)
                )
        complete = (
            result.pagination.offset == 0
            and not result.pagination.has_more
            and not any(item.related_entities_truncated for item in result.items)
        )
    else:
        raise HTTPException(422, "Unsupported observation result")
    metadata = Provenance(
        source_tool=tool,
        classification="retrieved_fact"
        if tool
        in {
            "data_management_get_governance_context",
            "data_management_get_responsibilities",
        }
        else "authoritative_calculation",
        selectors=Selectors.model_validate(
            {
                k: v
                for k, v in request.model_dump().items()
                if k in Selectors.model_fields
            }
        ),
        selector_fingerprint=hashlib.sha256(
            json.dumps(
                request.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
            ).encode()
        ).hexdigest(),
        produced_entities=refs[:100],
        entity_refs_complete=len(refs) <= 100,
        observed_at=service.now(),
        completeness="complete" if complete and len(refs) <= 100 else "partial",
    )
    payload = {
        "kind": "analysis_observation",
        "provenance": metadata.model_dump(mode="json"),
        "read_selector": request.model_dump(mode="json"),
        "snapshot_hash": _analysis_digest(result),
    }
    evidence_id, _ = service._save_evidence(
        kind, conversation_id, owner_id, "analysis_observation", payload
    )
    return evidence_id


def reauthorize_analysis(db: Session, actor: User, payload: dict) -> str:
    """Use the original typed selector and checked resource policy on delivery and historical replay."""
    metadata = Provenance.model_validate(payload["provenance"])
    model, operation = _analysis_contract(metadata.source_tool)
    request = model.model_validate(payload["read_selector"])
    if metadata.source_tool == "data_management_get_governance_context":
        result = operation(
            db,
            actor,
            request.entity_type,
            request.entity_id,
            sections=request.sections,
            offset=request.offset,
            limit=request.limit,
        )
    elif metadata.source_tool == "data_management_get_maturity":
        result = operation(db, actor, **request.model_dump())
    else:
        result = operation(db, actor, request)
    if _analysis_digest(result) != payload["snapshot_hash"]:
        raise HTTPException(409, "Evidence changed; refresh this investigation")
    return "Checked quality/context observation is current; original payload was not archived."
