"""Checked current-state measurements shared by API and agent adapters."""

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import case, exists, func, literal, select
from sqlalchemy.orm import Session

from app.authorization import policy
from app.authorization.principal import AgentPrincipal, Principal
from app.business_terms.asset_mapping_service import eligible_mapping_pairs
from app.business_terms.models.term import BusinessTerm
from app.business_values.model import BusinessValue
from app.critical_data_elements import repository as cdes
from app.critical_data_elements.model import CriticalDataElement
from app.data_products.model import DataProduct, DataProductUseCase
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.glossaries.repository import restrict_to_visible
from app.use_cases.model import UseCase
from app.users.model import User

from .metric_catalogue import BY_ID, MetricId
from .queries import meaningful_business_value
from .service import _resolve_scope, authorize_evaluation, establish_snapshot


class SharedMetricResult(BaseModel):
    """Keep a measured count distinct from completeness and availability."""

    metric_id: MetricId
    definition_version: str = "1.0.0"
    evaluated_at: datetime
    requested_domain_ids: list[int]
    resolved_domain_ids: list[int]
    include_enterprise_shared: bool
    include_unassigned: bool
    lifecycle_filters: list[str]
    numerator: int
    denominator: int
    percentage: Decimal | None
    unit: Literal["percent"] = "percent"
    rounding_policy: Literal["one_decimal_half_up"] = "one_decimal_half_up"
    measurement_status: Literal["measured", "not_applicable", "unavailable"]
    completeness: Literal["complete", "partial", "unknown"]
    limitations: list[str] = Field(default_factory=list)
    breakdowns: dict[str, int]
    evidence_refs: list[str] = Field(default_factory=list)


class SharedMetricInput(BaseModel):
    """Keep model-supplied filters narrow and distinct from caller authority."""

    model_config = ConfigDict(extra="forbid")

    metric_id: MetricId
    domain_ids: list[int] | None = Field(default=None, min_length=1, max_length=100)
    include_enterprise_shared: bool | None = None
    include_unassigned: bool | None = None


class SharedMetricRecord(BaseModel):
    entity_id: int
    name: str


class SharedMetricRecordPage(BaseModel):
    """Bound the exact numerator identities behind one shared metric."""

    metric_id: MetricId
    definition_version: str = "1.0.0"
    requested_domain_ids: list[int]
    resolved_domain_ids: list[int]
    include_enterprise_shared: bool
    include_unassigned: bool
    total: int
    offset: int
    limit: int
    records: list[SharedMetricRecord]
    has_more: bool
    evaluated_at: datetime


class SharedMetricPopulationRecord(SharedMetricRecord):
    entity_type: Literal["data_product", "use_case", "critical_data_element"]
    business_term_id: int | None = None
    classification: str
    qualifies: bool


class SharedMetricPopulationPage(BaseModel):
    """An exact bounded numerator or denominator page, not a search approximation."""

    population: Literal["numerator", "denominator"]
    total: int = Field(
        description="Size of the readable selected population, which can differ from the authorized aggregate under independent record visibility."
    )
    offset: int
    limit: int
    records: list[SharedMetricPopulationRecord]
    has_more: bool
    next_offset: int | None
    completeness: Literal["complete", "partial"] = Field(
        description="Whether this page contains the entire readable selected population."
    )
    completeness_scope: Literal["authorized_population"] = "authorized_population"
    authorization_filtered: bool = False
    metric_population_complete: bool | None = Field(
        default=None,
        description="Whether readable identities are known to cover the full measured population, not whether this page contains all of them; null when authorization may omit identities.",
    )


def _population(metric_id: MetricId):
    """Select one row per accountable root before grouping or paging."""
    if metric_id == "data_product.registered_reuse_pct":
        consumers = (
            select(func.count(func.distinct(DataProductUseCase.use_case_id)))
            .select_from(DataProductUseCase)
            .join(UseCase, UseCase.id == DataProductUseCase.use_case_id)
            .where(
                DataProductUseCase.data_product_id == DataProduct.id,
                UseCase.status == "active",
            )
            .scalar_subquery()
        )
        classification = case(
            (consumers == 0, literal("zero_consumers")),
            (consumers == 1, literal("one_consumer")),
            else_=literal("two_or_more_consumers"),
        )
        return select(
            DataProduct.id.label("entity_id"),
            DataProduct.name.label("name"),
            DataProduct.domain_id.label("domain_id"),
            classification.label("classification"),
            (consumers >= 2).label("qualifies"),
        ).where(DataProduct.status == "published")
    if metric_id == "use_case.missing_recorded_business_value_pct":
        recorded = exists(
            select(BusinessValue.id).where(
                BusinessValue.use_case_id == UseCase.id,
                meaningful_business_value(),
            )
        )
        return select(
            UseCase.id.label("entity_id"),
            UseCase.name.label("name"),
            UseCase.domain_id.label("domain_id"),
            case((recorded, literal("recorded")), else_=literal("missing")).label(
                "classification"
            ),
            (~recorded).label("qualifies"),
        ).where(UseCase.status == "active")
    # A term-to-Asset assertion is the only path that can establish CDE mapping.
    mappings = eligible_mapping_pairs().subquery("eligible_term_asset_mappings")
    counts = (
        select(
            mappings.c.term_id,
            func.count(func.distinct(mappings.c.asset_id)).label("mapped"),
            func.count(
                func.distinct(case((mappings.c.checked, mappings.c.asset_id)))
            ).label("checked"),
        )
        .group_by(mappings.c.term_id)
        .subquery("cde_direct_coverage")
    )
    mapped = func.coalesce(counts.c.mapped, 0)
    checked = func.coalesce(counts.c.checked, 0)
    classification = case(
        (mapped == 0, literal("unmapped")),
        (checked == 0, literal("no_coverage")),
        (checked == mapped, literal("full_coverage")),
        else_=literal("partial_coverage"),
    )
    return (
        select(
            CriticalDataElement.id.label("entity_id"),
            CriticalDataElement.business_term_id.label("business_term_id"),
            BusinessTerm.name.label("name"),
            CriticalDataElement.data_domain_id.label("domain_id"),
            classification.label("classification"),
            (checked > 0).label("qualifies"),
        )
        .join(BusinessTerm, BusinessTerm.id == CriticalDataElement.business_term_id)
        .outerjoin(counts, counts.c.term_id == CriticalDataElement.business_term_id)
        .where(CriticalDataElement.status == "APPROVED")
    )


def _scoped_population(
    metric_id: MetricId,
    domain_ids: tuple[int, ...],
    include_shared: bool,
    include_unassigned: bool,
    actor: User | None = None,
):
    """Filter accountable roots without restricting legitimate cross-domain evidence."""
    base = _population(metric_id).subquery("metric_roots")
    predicate = base.c.domain_id.in_(domain_ids)
    if metric_id == "cde.configured_quality_coverage_pct" and include_shared:
        predicate = predicate | base.c.domain_id.is_(None)
    if metric_id != "cde.configured_quality_coverage_pct" and include_unassigned:
        predicate = predicate | base.c.domain_id.is_(None)
    selected = select(base).where(predicate)
    if actor is not None and metric_id == "cde.configured_quality_coverage_pct":
        visible = (
            cdes.visible(actor).with_only_columns(CriticalDataElement.id).subquery()
        )
        selected = selected.where(base.c.entity_id.in_(select(visible.c.id)))
    return selected.subquery("scoped_metric_roots")


def _result(
    db: Session,
    metric_id: MetricId,
    roots,
    requested: list[int],
    resolved: list[int],
    include_shared: bool,
    include_unassigned: bool,
) -> SharedMetricResult:
    """Calculate exact counts once for both enterprise and Domain consumers."""
    rows = db.execute(
        select(
            roots.c.classification,
            func.count(),
            func.sum(case((roots.c.qualifies, 1), else_=0)),
        ).group_by(roots.c.classification)
    ).all()
    breakdowns = {str(row.classification): int(row[1]) for row in rows}
    denominator = sum(breakdowns.values())
    numerator = sum(int(row[2] or 0) for row in rows)
    definition = BY_ID[metric_id]
    return SharedMetricResult(
        metric_id=metric_id,
        evaluated_at=datetime.now(UTC),
        requested_domain_ids=requested,
        resolved_domain_ids=resolved,
        include_enterprise_shared=include_shared,
        include_unassigned=include_unassigned,
        lifecycle_filters=[definition.lifecycle_filters],
        numerator=numerator,
        denominator=denominator,
        percentage=(Decimal(numerator) * 100 / denominator).quantize(
            Decimal("0.1"), rounding=ROUND_HALF_UP
        )
        if denominator
        else None,
        measurement_status="measured" if denominator else "not_applicable",
        completeness="complete",
        limitations=list(definition.limitations),
        breakdowns=breakdowns,
    )


def measure(
    db: Session,
    actor: Principal,
    metric_id: MetricId,
    *,
    domain_ids: list[int] | None = None,
    include_enterprise_shared: bool | None = None,
    include_unassigned: bool | None = None,
) -> SharedMetricResult:
    """Evaluate a versioned metric under the existing enterprise maturity grant."""
    authorize_evaluation(actor)
    establish_snapshot(db)
    scope, _ = _resolve_scope(
        db, domain_ids, "direct", include_enterprise_shared, include_unassigned
    )
    roots = _scoped_population(
        metric_id,
        scope.domain_ids,
        scope.include_enterprise_shared,
        scope.include_unassigned,
    )
    return _result(
        db,
        metric_id,
        roots,
        list(scope.requested_domain_ids),
        list(scope.domain_ids),
        scope.include_enterprise_shared,
        scope.include_unassigned,
    )


def list_metric_population(
    db: Session,
    actor: Principal,
    measurement: SharedMetricResult,
    *,
    population: Literal["numerator", "denominator"],
    offset: int = 0,
    limit: int = 5,
) -> SharedMetricPopulationPage:
    """Reuse the measured root predicate and resolved scope for exact population navigation."""
    authorize_evaluation(actor)
    if offset < 0 or not 1 <= limit <= 50:
        raise HTTPException(422, "Invalid metric population page")
    roots = _scoped_population(
        measurement.metric_id,
        tuple(measurement.resolved_domain_ids),
        measurement.include_enterprise_shared,
        measurement.include_unassigned,
    )
    query = select(roots)
    # Aggregate permission is distinct from permission to identify each contributing record.
    filtered = isinstance(actor, AgentPrincipal) or (
        measurement.metric_id == "cde.configured_quality_coverage_pct"
        and not policy.is_admin(actor)
    )
    if measurement.metric_id == "cde.configured_quality_coverage_pct":
        visible = restrict_to_visible(
            select(CriticalDataElement.id)
            .join(BusinessTerm, BusinessTerm.id == CriticalDataElement.business_term_id)
            .join(Glossary, Glossary.id == BusinessTerm.glossary_id),
            actor,
        )
        if isinstance(actor, AgentPrincipal):
            visible = visible.where(
                CriticalDataElement.data_domain_id == actor.domain_id
            )
        query = query.where(roots.c.entity_id.in_(visible))
    elif isinstance(actor, AgentPrincipal):
        model = (
            DataProduct
            if measurement.metric_id == "data_product.registered_reuse_pct"
            else UseCase
        )
        query = query.where(
            roots.c.entity_id.in_(
                select(model.id).where(model.domain_id == actor.domain_id)
            )
        )
    if population == "numerator":
        query = query.where(roots.c.qualifies.is_(True))
    total = int(db.scalar(select(func.count()).select_from(query.subquery())) or 0)
    expected = (
        measurement.numerator if population == "numerator" else measurement.denominator
    )
    if not filtered and total != expected:
        raise HTTPException(409, "Measurement changed; retry the measurement")
    rows = db.execute(
        query.order_by(roots.c.name, roots.c.entity_id).offset(offset).limit(limit)
    ).all()
    more = offset + len(rows) < total
    entity_type: Literal["data_product", "use_case", "critical_data_element"] = (
        "critical_data_element"
        if measurement.metric_id == "cde.configured_quality_coverage_pct"
        else "data_product"
        if measurement.metric_id == "data_product.registered_reuse_pct"
        else "use_case"
    )
    return SharedMetricPopulationPage(
        population=population,
        total=total,
        offset=offset,
        limit=limit,
        records=[
            SharedMetricPopulationRecord(
                entity_id=row.entity_id,
                entity_type=entity_type,
                name=row.name,
                business_term_id=row._mapping.get("business_term_id"),
                classification=row.classification,
                qualifies=bool(row.qualifies),
            )
            for row in rows
        ],
        has_more=more,
        next_offset=offset + len(rows) if more else None,
        completeness="complete" if offset == 0 and not more else "partial",
        authorization_filtered=filtered,
        metric_population_complete=None if filtered else True,
    )


def measure_domain(
    db: Session, actor: User, metric_id: MetricId, domain_id: int
) -> SharedMetricResult:
    """Let catalogue readers see the same rule for one Domain and readable CDEs."""
    if actor.is_disabled:
        raise HTTPException(401, "Not authenticated")
    if db.get(Domain, domain_id) is None:
        raise HTTPException(404, "Domain not found")
    roots = _scoped_population(metric_id, (domain_id,), False, False, actor)
    return _result(db, metric_id, roots, [domain_id], [domain_id], False, False)


def list_metric_records(
    db: Session,
    actor: Principal,
    metric_id: MetricId,
    *,
    domain_ids: list[int] | None = None,
    include_enterprise_shared: bool | None = None,
    include_unassigned: bool | None = None,
    offset: int = 0,
    limit: int = 5,
) -> SharedMetricRecordPage:
    """Page checked numerator identities without inferring them from model prose."""
    if offset < 0 or not 1 <= limit <= 5:
        raise HTTPException(422, "Use a nonnegative offset and at most five records")
    authorize_evaluation(actor)
    establish_snapshot(db)
    scope, _ = _resolve_scope(
        db, domain_ids, "direct", include_enterprise_shared, include_unassigned
    )
    roots = _scoped_population(
        metric_id,
        scope.domain_ids,
        scope.include_enterprise_shared,
        scope.include_unassigned,
    )
    query = select(roots).where(roots.c.qualifies.is_(True))
    total = int(db.scalar(select(func.count()).select_from(query.subquery())) or 0)
    rows = db.execute(
        query.order_by(roots.c.name, roots.c.entity_id).offset(offset).limit(limit)
    ).all()
    return SharedMetricRecordPage(
        metric_id=metric_id,
        requested_domain_ids=list(scope.requested_domain_ids),
        resolved_domain_ids=list(scope.domain_ids),
        include_enterprise_shared=scope.include_enterprise_shared,
        include_unassigned=scope.include_unassigned,
        total=total,
        offset=offset,
        limit=limit,
        records=[
            SharedMetricRecord(entity_id=int(row.entity_id), name=str(row.name))
            for row in rows
        ],
        has_more=offset + len(rows) < total,
        evaluated_at=datetime.now(UTC),
    )


def domain_records(
    db: Session,
    actor: User,
    metric_id: MetricId,
    domain_id: int,
    offset: int,
    limit: int,
):
    """Page the exact numerator behind a Domain card from the shared predicate."""
    if metric_id not in BY_ID:
        raise HTTPException(422, "Unknown metric")
    if actor.is_disabled:
        raise HTTPException(401, "Not authenticated")
    if db.get(Domain, domain_id) is None:
        raise HTTPException(404, "Domain not found")
    roots = _scoped_population(metric_id, (domain_id,), False, False, actor)
    query = select(roots).where(roots.c.qualifies.is_(True))
    total = int(db.scalar(select(func.count()).select_from(query.subquery())) or 0)
    rows = db.execute(
        query.order_by(roots.c.name, roots.c.entity_id).offset(offset).limit(limit)
    )
    return total, [(int(row.entity_id), str(row.name)) for row in rows]
