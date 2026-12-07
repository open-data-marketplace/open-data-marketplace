"""Bounded asset evidence assembled from authoritative quality and governance readers."""

from contextlib import nullcontext
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import case, exists, func, select
from sqlalchemy.orm import Session, joinedload

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.authorization.agent_scope import scoped_agent_session
from app.authorization.principal import AgentPrincipal, Principal
from app.business_terms.asset_mapping import BusinessTermAssetMapping
from app.business_terms.asset_mapping_service import eligible_mapping_pairs
from app.business_terms.models.term import BusinessTerm
from app.critical_data_elements.model import CriticalDataElement
from app.data_issues import service as issues
from app.data_issues.model import DataIssueSubject
from app.data_management_maturity.metric_catalogue import BY_ID
from app.data_management_maturity.metric_measurement import _population
from app.data_products.model import DataProduct, DataProductAsset
from app.data_quality import hierarchy, scoring
from app.data_quality import service as quality
from app.data_quality.model import (
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.data_quality.schemas import (
    AssetReference,
    DataQualityAssetAggregate,
    DataQualityCheckRead,
    DataQualityResultRead,
    DataQualityTrend,
)
from app.glossaries.model import Glossary
from app.glossaries.repository import restrict_to_visible
from app.mcp import navigation
from app.mcp.navigation import NavigationEvidence, PageInput, reference

MAX_SCOPE_CHECKS = 5000
MAX_RESPONSE_BYTES = 256000


class AssetQualityInput(PageInput):
    """Inspect an exact Asset; resolve natural-language names with data_asset_search first."""

    asset_id: int = Field(gt=0)
    history_days: int = Field(default=30, ge=1, le=90)
    include_history: bool = True
    include_checks: bool = True
    include_coverage: bool = True
    include_issues: bool = True


class EvidenceWindow[T](BaseModel):
    """Counts describe only authorized records; restricted/not-requested is never an empty finding."""

    availability: Literal["available", "not_requested", "restricted"] = "available"
    completeness_scope: Literal["authorized_population"] = "authorized_population"
    population_visibility: Literal["may_exclude_inaccessible_records"] = (
        "may_exclude_inaccessible_records"
    )
    items: list[T] = Field(default_factory=list)
    total: int | None = None
    returned: int = 0
    offset: int = 0
    limit: int = 20
    complete: bool = False
    has_more: bool = False
    next_offset: int | None = None
    follow_up: str | None = None


class EntityContext(BaseModel):
    id: int
    name: str
    relationship: str


class ParentAssetContext(EntityContext):
    entity_type: Literal["data_asset"] = "data_asset"


class ProductContext(EntityContext):
    entity_type: Literal["data_product"] = "data_product"


class TermContext(EntityContext):
    entity_type: Literal["business_term"] = "business_term"


class AssetContext(AssetReference):
    description: str | None
    status: str
    parents: EvidenceWindow[ParentAssetContext]
    products: EvidenceWindow[ProductContext]


EvidenceState = Literal[
    "never_executed",
    "no_current_result",
    "stale",
    "execution_incomplete",
    "error",
    "evaluated",
]


class CheckEvidence(BaseModel):
    check: DataQualityCheckRead
    source: Literal["direct", "descendant"]
    included_in_current_score: bool
    classification: str
    critical_failure: bool
    evidence_state: EvidenceState


class CoverageEvidence(BaseModel):
    configured_checks: int
    active_checks: int
    direct_active_checks: int
    descendant_active_checks: int
    checks_with_any_result: int
    never_executed_checks: int = Field(
        description="Active checks with no recorded Result/Execution evidence; this does not prove they never ran outside recorded evidence."
    )
    checks_without_current_result: int
    stale_checks: int
    assets_without_active_checks: int
    assets_without_direct_checks: EvidenceWindow[AssetReference]
    coverage_basis: Literal[
        "active_check_configuration_and_fresh_completed_evidence"
    ] = "active_check_configuration_and_fresh_completed_evidence"
    limitation: str = "No direct active Check does not establish absent descendant monitoring; container aggregation and direct/CDE configured coverage are distinct."
    inheritance: Literal["parent_checks_do_not_cover_children"] = (
        "parent_checks_do_not_cover_children"
    )


class CDEContext(BaseModel):
    cde_id: int
    business_term_id: int
    name: str
    status: str
    data_domain_id: int | None
    eligible_for_headline: bool
    this_asset_eligible: bool
    this_asset_has_active_check: bool
    coverage_classification: str | None
    full_mapping_population_authorized: bool


class IssueContext(BaseModel):
    data_issue_id: int
    title: str
    status: str
    severity: str
    roles: list[str]
    created_at: datetime
    updated_at: datetime
    relationship: Literal["explicit_asset_subject"] = "explicit_asset_subject"


class ResultObservation(BaseModel):
    asset_id: int
    result: DataQualityResultRead


class HistoryEvidence(BaseModel):
    availability: Literal["available", "not_requested"]
    period_days: int
    basis: Literal["recorded_results_in_current_authorized_containment"] = (
        "recorded_results_in_current_authorized_containment"
    )
    results: EvidenceWindow[ResultObservation]
    direct_asset_daily_trend: DataQualityTrend | None = None
    trend_direction: None = None
    limitation: str = "Daily points may carry forward stored direct-Asset assessments; they are not daily executions. No backend direction classifier or historical containment reconstruction exists."


class QualityPolicy(BaseModel):
    """Versioned metadata references the existing scorer, never an alternative calculation."""

    policy_version: str
    outcome_scores: dict[str, Decimal]
    minimum_evidence_coverage: Decimal
    default_freshness_hours: int
    red_below: Decimal = scoring.RED_SCORE_THRESHOLD
    green_at_or_above: Decimal = scoring.GREEN_SCORE_THRESHOLD
    score_unit: Literal["points_0_to_100"] = "points_0_to_100"
    definition: str


class AssetQualityEvidence(BaseModel):
    asset: AssetContext
    quality: DataQualityAssetAggregate
    monitored: bool = Field(
        description="At least one active check has fresh, completed, usable pass/warn/fail evidence."
    )
    has_active_configuration: bool
    ever_observed: bool
    status_reason: str
    policy: QualityPolicy
    coverage: CoverageEvidence | None
    checks: EvidenceWindow[CheckEvidence]
    history: HistoryEvidence
    business_terms: EvidenceWindow[TermContext]
    critical_data_elements: EvidenceWindow[CDEContext]
    cde_coverage_definition: dict[str, str]
    issues: EvidenceWindow[IssueContext]
    complete: bool
    content_complete: bool
    omitted_fields: list[str]
    evidence: NavigationEvidence
    limitations: list[str]


def _window[T](
    items: list[T], total: int, data: AssetQualityInput, follow_up: str | None = None
) -> EvidenceWindow[T]:
    # A stable offset is shared by independent section windows; detailed tools retain their own pagination.
    more = data.offset + len(items) < total
    return EvidenceWindow(
        items=items,
        total=total,
        returned=len(items),
        offset=data.offset,
        limit=data.limit,
        complete=data.offset == 0 and not more,
        has_more=more,
        next_offset=data.offset + len(items) if more else None,
        follow_up=follow_up,
    )


def _text(
    value: str | None, path: str, omitted: list[str], limit: int = 2000
) -> str | None:
    # Oversize provider text is marked rather than allowed to consume an unbounded tool response.
    if value is not None and len(value) > limit:
        omitted.append(path)
        return value[:limit]
    return value


def read_asset_quality(
    db: Session, actor: Principal, data: AssetQualityInput
) -> AssetQualityEvidence:
    """Apply the same scope even when invoked directly rather than through MCP middleware."""
    with (
        scoped_agent_session(db, actor)
        if isinstance(actor, AgentPrincipal)
        else nullcontext()
    ):
        with db.no_autoflush:
            navigation._asset(db, actor, data.asset_id)
            return _read(db, actor, data)


def _read(
    db: Session, actor: Principal, data: AssetQualityInput
) -> AssetQualityEvidence:
    # Complete current-state calculations precede bounded detail pages; snapshots are never persisted here.
    now = datetime.now(UTC).replace(tzinfo=None)
    asset = quality._read_asset(data.asset_id, db)
    ids = hierarchy.containment_asset_ids(db, data.asset_id)
    configured = int(
        db.scalar(
            select(func.count())
            .select_from(DataQualityCheck)
            .where(DataQualityCheck.asset_id.in_(ids))
        )
        or 0
    )
    if configured > MAX_SCOPE_CHECKS:
        raise HTTPException(
            422, "Quality evidence scope is too large; inspect a narrower Asset"
        )
    aggregate = hierarchy.read_asset_aggregate(
        db, data.asset_id, offset=data.offset, limit=data.limit, now=now
    )
    active, current = scoring.load_quality_evidence(db, ids)
    any_result = set(
        db.scalars(
            select(DataQualityResult.check_id)
            .join(DataQualityCheck)
            .where(DataQualityCheck.asset_id.in_(ids))
            .distinct()
        )
    )
    classified: dict[int, tuple[str, bool, EvidenceState]] = {}
    for check in active:
        result, execution = current.get(check.id, (None, None))
        classification, critical = scoring.classify_check_result(
            check, result, execution, now
        )
        state = (
            "never_executed"
            if check.id not in any_result
            else "no_current_result"
            if result is None
            else "error"
            if classification == "error"
            else "execution_incomplete"
            if execution is None or execution.execution_status != "completed"
            else "stale"
            if classification == "missing"
            else "evaluated"
        )
        classified[check.id] = (classification, critical, state)
    omitted: list[str] = []
    parents = (
        select(Asset.id, Asset.name)
        .join(AssetRelationship, AssetRelationship.source_asset_id == Asset.id)
        .join(
            AssetRelationshipType,
            AssetRelationshipType.id == AssetRelationship.relationship_type_id,
        )
        .where(
            AssetRelationship.target_asset_id == data.asset_id,
            AssetRelationshipType.code == "contains",
            AssetRelationshipType.is_active.is_(True),
        )
        .distinct()
    )
    products = (
        select(DataProduct.id, DataProduct.name)
        .join(DataProductAsset)
        .where(DataProductAsset.asset_id == data.asset_id)
        .distinct()
    )

    def context_window[T: EntityContext](
        query, relationship, model: type[T]
    ) -> EvidenceWindow[T]:
        # Filtered SQL counts and stable IDs describe the same authorized relationship population.
        total = int(db.scalar(select(func.count()).select_from(query.subquery())) or 0)
        rows = db.execute(
            query.order_by(
                Asset.id if relationship == "recorded_contains" else DataProduct.id
            )
            .offset(data.offset)
            .limit(data.limit)
        )
        return _window(
            [
                model(
                    id=r.id,
                    name=_text(r.name, relationship, omitted, 500) or "",
                    relationship=relationship,
                )
                for r in rows
            ],
            total,
            data,
        )

    identity = quality._asset_reference(asset)
    if isinstance(actor, AgentPrincipal) and identity.data_domain_id != actor.domain_id:
        identity = identity.model_copy(
            update={"data_domain_id": None, "data_domain_name": None}
        )
    context = AssetContext(
        **identity.model_dump(),
        description=_text(asset.description, "asset.description", omitted),
        status=asset.status,
        parents=context_window(parents, "recorded_contains", ParentAssetContext),
        products=context_window(products, "associated_product", ProductContext),
    )
    checks = (
        _checks(db, actor, data, ids, classified, any_result, omitted, now)
        if data.include_checks
        else EvidenceWindow[CheckEvidence](availability="not_requested")
    )
    history = _history(db, data, ids, now, omitted)
    terms, cdes = _governance(db, actor, data, asset, omitted)
    issue_page = _issues(db, actor, data, omitted)
    # Expose a bounded navigation page for uncovered physical Assets, never a claim that parent checks cover them.
    from app.source_systems.model import SourceSystem

    uncovered_ids = sorted(set(ids) - {c.asset_id for c in active})
    uncovered_rows = (
        list(
            db.scalars(
                select(Asset)
                .where(Asset.id.in_(uncovered_ids))
                .options(
                    joinedload(Asset.asset_type),
                    joinedload(Asset.source_system).joinedload(
                        SourceSystem.data_domain
                    ),
                )
                .order_by(Asset.id)
                .offset(data.offset)
                .limit(data.limit)
            )
        )
        if data.include_coverage
        else []
    )
    uncovered = [quality._asset_reference(row) for row in uncovered_rows]
    if isinstance(actor, AgentPrincipal):
        uncovered = [
            row.model_copy(update={"data_domain_id": None, "data_domain_name": None})
            if row.data_domain_id != actor.domain_id
            else row
            for row in uncovered
        ]
    coverage = (
        CoverageEvidence(
            configured_checks=configured,
            active_checks=len(active),
            direct_active_checks=aggregate.direct.total_checks,
            descendant_active_checks=aggregate.total_checks
            - aggregate.direct.total_checks,
            checks_with_any_result=sum(c.id in any_result for c in active),
            never_executed_checks=sum(c.id not in any_result for c in active),
            checks_without_current_result=sum(c.id not in current for c in active),
            stale_checks=sum(v[2] == "stale" for v in classified.values()),
            assets_without_active_checks=len(uncovered_ids),
            assets_without_direct_checks=_window(
                uncovered,
                len(uncovered_ids),
                data,
                "Repeat data_quality_get_asset with next_offset; items[].id feeds data_asset_get(asset_id) or data_quality_get_asset(asset_id).",
            ),
        )
        if data.include_coverage
        else None
    )
    refs = [reference("data_asset", data.asset_id)]
    refs.extend(reference("data_asset", row.id) for row in uncovered)
    refs.extend(reference("data_asset", r.asset_id) for r in aggregate.assets)
    for item in checks.items:
        refs.extend(
            [
                reference("data_quality_check", item.check.id),
                reference("data_asset", item.check.asset_id),
            ]
        )
        if item.check.latest_result:
            refs.extend(
                [
                    reference("data_quality_result", item.check.latest_result.id),
                    reference(
                        "data_quality_execution", item.check.latest_result.execution_id
                    ),
                ]
            )
    for observation in history.results.items:
        refs.extend(
            [
                reference("data_quality_result", observation.result.id),
                reference("data_quality_execution", observation.result.execution_id),
                reference("data_quality_check", observation.result.check_id),
                reference("data_asset", observation.asset_id),
            ]
        )
    refs.extend(reference("critical_data_element", row.cde_id) for row in cdes.items)
    refs.extend(reference("data_asset", row.id) for row in context.parents.items)
    refs.extend(reference("data_product", row.id) for row in context.products.items)
    refs.extend(reference("business_term", row.id) for row in terms.items)
    refs.extend(reference("data_issue", row.data_issue_id) for row in issue_page.items)
    windows = [
        checks,
        history.results,
        terms,
        cdes,
        issue_page,
        context.parents,
        context.products,
    ]
    if coverage is not None:
        windows.append(coverage.assets_without_direct_checks)
    definition = BY_ID["cde.configured_quality_coverage_pct"]
    result = AssetQualityEvidence(
        asset=context,
        quality=aggregate,
        monitored=aggregate.passed_checks
        + aggregate.warned_checks
        + aggregate.failed_checks
        > 0,
        has_active_configuration=aggregate.total_checks > 0,
        ever_observed=bool(any_result),
        status_reason="critical_failure"
        if aggregate.critical_failure
        else "no_eligible_evidence"
        if aggregate.score is None
        else "insufficient_fresh_evidence"
        if aggregate.coverage < scoring.MINIMUM_COVERAGE
        else "backend_score_band",
        policy=QualityPolicy(
            **{
                "policy_version": scoring.POLICY_VERSION,
                "outcome_scores": {
                    k: str(v) for k, v in scoring.OUTCOME_SCORES.items()
                },
                "minimum_evidence_coverage": str(scoring.MINIMUM_COVERAGE),
                "default_freshness_hours": scoring.DEFAULT_FRESHNESS_HOURS,
                "definition": "data_quality.scoring.calculate_asset_quality; weighted fresh completed pass/warn/fail evidence; critical failure overrides RAG. Direct and descendant checks are never inherited downward.",
            }
        ),
        coverage=coverage,
        checks=checks,
        history=history,
        business_terms=terms,
        critical_data_elements=cdes,
        cde_coverage_definition={
            "metric_id": definition.metric_id,
            "definition_version": str(definition.definition_version),
            "relationship_basis": "CDE -> Business Term -> explicit eligible Asset mappings; approved CDE headline; no Product-derived substitution",
        },
        issues=issue_page,
        complete=all(w.complete for w in windows if w.availability == "available")
        and not any(w.availability == "restricted" for w in windows)
        and data.offset == 0
        and data.offset + len(aggregate.assets) >= aggregate.contributing_assets,
        content_complete=not omitted,
        omitted_fields=omitted,
        evidence=NavigationEvidence(
            source_tool="data_quality_get_asset",
            arguments=data.model_dump(mode="json"),
            observed_at=now.replace(tzinfo=UTC),
            references=list({(r.entity_type, r.entity_id): r for r in refs}.values()),
        ),
        limitations=[
            "Only authorized current physical containment is included; no assertion is made about hidden populations.",
            "Configured monitoring, fresh execution coverage, measured quality and CDE coverage are distinct.",
            "Never-executed labels mean no recorded Result/Execution evidence for that Check; unlinked attempts or external runs cannot be established.",
            "Inactive/deprecated checks do not contribute to current scoring. History preserves recorded thresholds and outcomes, not reconstructed past check configuration.",
            "The daily trend is the requested Asset's stored direct assessment series, not retrospective hierarchical scoring or a direction classification.",
            "Parent references are recorded contains links; they never imply quality inheritance or quantified business impact.",
            "Independent agents cannot read Data Issues through this tool; restricted is not evidence of absence.",
        ],
    )
    if len(result.model_dump_json().encode()) > MAX_RESPONSE_BYTES:
        raise HTTPException(
            422,
            "Quality evidence exceeds the response budget; reduce limit or disable optional details",
        )
    return result


def _checks(
    db: Session,
    actor: Principal,
    data: AssetQualityInput,
    ids: list[int],
    classified: dict[int, tuple[str, bool, EvidenceState]],
    any_result: set[int],
    omitted: list[str],
    now: datetime,
) -> EvidenceWindow[CheckEvidence]:
    # Current markers, rather than newest IDs, are the ingestion service's authoritative result selection.
    from app.source_systems.model import SourceSystem

    outcome = scoring.check_outcome_expression(now)
    statement = (
        select(DataQualityCheck, DataQualityResult, outcome.label("current_outcome"))
        .outerjoin(
            DataQualityResult, DataQualityResult.current_check_id == DataQualityCheck.id
        )
        .outerjoin(
            DataQualityExecution,
            DataQualityExecution.id == DataQualityResult.execution_id,
        )
        .where(DataQualityCheck.asset_id.in_(ids))
    )
    total = int(db.scalar(select(func.count()).select_from(statement.subquery())) or 0)
    # Surface actionable failures first without changing the complete aggregate population.
    priority = case(
        (outcome == "fail", 0),
        (outcome == "error", 1),
        (outcome == "warn", 2),
        (outcome == "not_evaluated", 3),
        else_=4,
    )
    rows = db.execute(
        statement.options(
            joinedload(DataQualityCheck.asset).joinedload(Asset.asset_type),
            joinedload(DataQualityCheck.asset)
            .joinedload(Asset.source_system)
            .joinedload(SourceSystem.data_domain),
            joinedload(DataQualityResult.execution),
        )
        .order_by((DataQualityCheck.status != "active"), priority, DataQualityCheck.id)
        .offset(data.offset)
        .limit(data.limit)
    )
    items = []
    for check, result, current_outcome in rows:
        view = quality._check_read(check, result).model_copy(
            update={
                "current_outcome": current_outcome,
                "score": scoring.OUTCOME_SCORES.get(current_outcome),
            }
        )
        # Bound provider fields individually so large text cannot erase stable Result/Execution identities.
        latest = (
            DataQualityResultRead.model_validate(
                navigation._bounded(
                    quality._history_result(result),
                    omitted,
                    f"checks.{check.id}.latest_result",
                )
            )
            if result is not None
            else None
        )
        view.latest_result = None
        if (
            isinstance(actor, AgentPrincipal)
            and view.asset
            and view.asset.data_domain_id != actor.domain_id
        ):
            view.asset = view.asset.model_copy(
                update={"data_domain_id": None, "data_domain_name": None}
            )
        view = DataQualityCheckRead.model_validate(
            navigation._bounded(view, omitted, f"checks.{check.id}")
        )
        view.latest_result = latest
        classification, critical, state = classified.get(
            check.id,
            (
                "inactive",
                False,
                "no_current_result" if check.id in any_result else "never_executed",
            ),
        )
        if check.status != "active" and result is not None:
            # Disabled rules retain their recorded observations but never affect the effective score or critical override.
            classification, _ = scoring.classify_check_result(
                check, result, result.execution, now
            )
            state = (
                "error"
                if classification == "error"
                else "execution_incomplete"
                if result.execution.execution_status != "completed"
                else "stale"
                if classification == "missing"
                else "evaluated"
            )
        items.append(
            CheckEvidence(
                check=view,
                source="direct" if check.asset_id == data.asset_id else "descendant",
                included_in_current_score=check.status == "active"
                and classification in scoring.OUTCOME_SCORES,
                classification=classification,
                critical_failure=critical,
                evidence_state=state,
            )
        )
    return _window(
        items,
        total,
        data,
        "Repeat data_quality_get_asset with next_offset; for one Asset use data_quality_list_checks(data_asset_id), then data_quality_get_check_history(data_quality_check_id).",
    )


def _history(
    db: Session,
    data: AssetQualityInput,
    ids: list[int],
    now: datetime,
    omitted: list[str],
) -> HistoryEvidence:
    # History is paginated in SQL; stored direct-Asset daily assessments remain separate from execution observations.
    if not data.include_history:
        return HistoryEvidence(
            availability="not_requested",
            period_days=data.history_days,
            results=EvidenceWindow[ResultObservation](availability="not_requested"),
        )
    start = datetime.combine(
        now.date() - timedelta(days=data.history_days - 1), time.min
    )
    statement = (
        select(DataQualityResult, DataQualityCheck.asset_id)
        .join(DataQualityCheck)
        .where(
            DataQualityCheck.asset_id.in_(ids),
            DataQualityResult.executed_at >= start,
            DataQualityResult.executed_at
            < datetime.combine(now.date() + timedelta(days=1), time.min),
        )
    )
    total = int(db.scalar(select(func.count()).select_from(statement.subquery())) or 0)
    rows = db.execute(
        statement.options(joinedload(DataQualityResult.execution))
        .order_by(DataQualityResult.executed_at.desc(), DataQualityResult.id.desc())
        .offset(data.offset)
        .limit(data.limit)
    )
    items = []
    for result, asset_id in rows:
        value = quality._history_result(result)
        value = DataQualityResultRead.model_validate(
            navigation._bounded(value, omitted, f"history.{result.id}")
        )
        items.append(ResultObservation(asset_id=asset_id, result=value))
    return HistoryEvidence(
        availability="available",
        period_days=data.history_days,
        results=_window(
            items,
            total,
            data,
            "Repeat data_quality_get_asset with next_offset; data_quality_get_check_history accepts one returned check_id.",
        ),
        direct_asset_daily_trend=quality.read_quality_trend(
            db, asset_id=data.asset_id, days=data.history_days
        ),
    )


def _governance(
    db: Session,
    actor: Principal,
    data: AssetQualityInput,
    asset: Asset,
    omitted: list[str],
) -> tuple[EvidenceWindow[TermContext], EvidenceWindow[CDEContext]]:
    # Only explicit Term mappings establish CDE context; Product membership is not a substitute.
    terms_query = restrict_to_visible(
        select(BusinessTerm)
        .join(Glossary)
        .join(BusinessTermAssetMapping)
        .where(BusinessTermAssetMapping.asset_id == asset.id),
        actor,
    )
    total_terms = int(
        db.scalar(select(func.count()).select_from(terms_query.subquery())) or 0
    )
    terms = list(
        db.scalars(
            terms_query.order_by(BusinessTerm.id).offset(data.offset).limit(data.limit)
        )
    )
    term_page = _window(
        [
            TermContext(
                id=t.id,
                name=_text(t.name, "business_terms.name", omitted, 500) or "",
                relationship="explicit_asset_mapping",
            )
            for t in terms
        ],
        total_terms,
        data,
        "Repeat data_quality_get_asset with next_offset; business_term_get(business_term_id) exposes explicit mapped Assets.",
    )
    cde_query = restrict_to_visible(
        select(CriticalDataElement, BusinessTerm.name)
        .join(BusinessTerm)
        .join(Glossary)
        .join(BusinessTermAssetMapping)
        .where(BusinessTermAssetMapping.asset_id == asset.id),
        actor,
    )
    if isinstance(actor, AgentPrincipal):
        cde_query = cde_query.where(
            CriticalDataElement.data_domain_id == actor.domain_id
        )
    total_cdes = int(
        db.scalar(select(func.count()).select_from(cde_query.subquery())) or 0
    )
    cdes = list(
        db.execute(
            cde_query.order_by(CriticalDataElement.id)
            .offset(data.offset)
            .limit(data.limit)
        )
    )
    eligible = set(
        db.scalars(
            eligible_mapping_pairs()
            .where(BusinessTermAssetMapping.asset_id == asset.id)
            .with_only_columns(BusinessTermAssetMapping.business_term_id)
        )
    )
    active = bool(
        db.scalar(
            select(
                exists().where(
                    DataQualityCheck.asset_id == asset.id,
                    DataQualityCheck.status == "active",
                )
            )
        )
    )
    classifications = {}
    if not isinstance(actor, AgentPrincipal) and cdes:
        population = _population("cde.configured_quality_coverage_pct").subquery()
        classifications = {
            row.entity_id: row.classification
            for row in db.execute(
                select(population.c.entity_id, population.c.classification).where(
                    population.c.entity_id.in_([c.id for c, _ in cdes])
                )
            )
        }
    # A scoped Agent cannot establish whether other, inaccessible mapped Assets cover the whole CDE.
    items = [
        CDEContext(
            cde_id=c.id,
            business_term_id=c.business_term_id,
            name=_text(name, "critical_data_elements.name", omitted, 500) or "",
            status=c.status.value,
            data_domain_id=c.data_domain_id,
            eligible_for_headline=c.status.value == "APPROVED",
            this_asset_eligible=c.business_term_id in eligible,
            this_asset_has_active_check=active and c.business_term_id in eligible,
            coverage_classification=classifications.get(c.id),
            full_mapping_population_authorized=not isinstance(actor, AgentPrincipal),
        )
        for c, name in cdes
    ]
    return term_page, _window(
        items,
        total_cdes,
        data,
        "Repeat data_quality_get_asset with next_offset; use data_management_get_metric for the approved-CDE headline, not execution quality.",
    )


def _issues(
    db: Session, actor: Principal, data: AssetQualityInput, omitted: list[str]
) -> EvidenceWindow[IssueContext]:
    # Independent Agents have no general Issue-read policy; their mutation grants do not authorize disclosure.
    if not data.include_issues:
        return EvidenceWindow[IssueContext](availability="not_requested")
    if isinstance(actor, AgentPrincipal):
        return EvidenceWindow[IssueContext](availability="restricted")
    page = issues.list_issues(
        db,
        actor,
        issues.IssueFilters(subject_type="asset", subject_id=data.asset_id),
        data.offset,
        data.limit,
        "updated",
    )
    roles: dict[int, list[str]] = {}
    for issue_id, role in db.execute(
        select(DataIssueSubject.issue_id, DataIssueSubject.role)
        .where(
            DataIssueSubject.issue_id.in_([row.id for row in page.items]),
            DataIssueSubject.asset_id == data.asset_id,
        )
        .order_by(DataIssueSubject.id)
    ):
        roles.setdefault(issue_id, []).append(role)
    return _window(
        [
            IssueContext(
                data_issue_id=row.id,
                title=_text(row.title, "issues.title", omitted, 500) or "",
                status=row.status,
                severity=row.severity,
                roles=roles.get(row.id, []),
                created_at=row.created_at,
                updated_at=row.updated_at,
            )
            for row in page.items
        ],
        page.total,
        data,
        "data_issue_get(data_issue_id) returns independently authorized details; indirect shared-Product/Source issues are excluded.",
    )
