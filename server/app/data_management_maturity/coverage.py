"""Configured Data Quality coverage for maturity populations and bounded evidence."""

from datetime import UTC, datetime
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import case, exists, func, literal, select
from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.authorization.principal import Principal
from app.business_terms.models.term import BusinessTerm
from app.critical_data_elements.model import CriticalDataElement
from app.data_management_maturity.queries import (
    BUCKET_DOMAIN,
    BUCKET_SHARED,
    BUCKET_UNASSIGNED,
    QueryScope,
    apply_scope,
)
from app.data_management_maturity.schemas import Attribution, EvaluationMetadata
from app.data_management_maturity.service import (
    _attribution,
    _evaluation,
    _percentage,
    _resolve_scope,
    authorize_evaluation,
    establish_snapshot,
)
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductBusinessTerm,
)
from app.data_quality.model import DataQualityCheck
from app.domains.model import Domain
from app.source_systems.model import SourceSystem

CoverageKey = Literal[
    "approved_cdes_with_data_quality_coverage_gaps",
    "data_products_with_data_quality_coverage_gaps",
    "source_systems_with_data_quality_coverage_gaps",
    "data_assets_without_active_checks",
]
Classification = Literal["fully_covered", "partially_covered", "uncovered", "unmapped"]
PARENT_KEYS: tuple[CoverageKey, ...] = (
    "approved_cdes_with_data_quality_coverage_gaps",
    "data_products_with_data_quality_coverage_gaps",
    "source_systems_with_data_quality_coverage_gaps",
)


class CoverageDefinition(BaseModel):
    key: CoverageKey
    version: str = "1.0.0"
    label: str
    entity_type: str
    association_basis: str
    denominator_explanation: str
    caveat: str = "An active directly attached check establishes configured coverage; execution outcomes measure quality separately."


DEFINITIONS = [
    CoverageDefinition(
        key="approved_cdes_with_data_quality_coverage_gaps",
        label="Approved CDEs with coverage gaps",
        entity_type="critical_data_element",
        association_basis="Approved CDE designation → current Business Term → published Product–Term link → published Data Product → Product–Asset association",
        denominator_explanation="Mapped approved CDE designations on current, non-archived Terms",
    ),
    CoverageDefinition(
        key="data_products_with_data_quality_coverage_gaps",
        label="Data Products with coverage gaps",
        entity_type="data_product",
        association_basis="Published Data Product → Product–Asset association",
        denominator_explanation="Mapped published Data Products",
    ),
    CoverageDefinition(
        key="source_systems_with_data_quality_coverage_gaps",
        label="Source Systems with coverage gaps",
        entity_type="source_system",
        association_basis="Source System → directly assigned eligible Assets",
        denominator_explanation="Source Systems with at least one eligible Asset, including inactive systems",
    ),
    CoverageDefinition(
        key="data_assets_without_active_checks",
        label="Assets without active checks",
        entity_type="data_asset",
        association_basis="Eligible Asset → directly attached active Data Quality Check",
        denominator_explanation="Active, deprecated, or missing Assets",
    ),
]


class CoverageMetric(BaseModel):
    key: CoverageKey
    numerator: int
    denominator: int
    percentage: float | None
    percentage_status: Literal["available", "not_applicable"]
    fully_covered: int
    partially_covered: int
    uncovered: int
    unmapped: int


class CoverageRow(BaseModel):
    attribution: Attribution
    metrics: list[CoverageMetric]


class CoverageFilters(BaseModel):
    requested_domain_ids: list[int]
    domain_scope: Literal["direct", "descendants"]
    resolved_domain_ids: list[int]
    include_enterprise_shared: bool
    include_unassigned: bool
    kpi_keys: list[CoverageKey]


class CoverageOverview(BaseModel):
    definitions: list[CoverageDefinition]
    summary: list[CoverageMetric]
    rows: list[CoverageRow]
    filters: CoverageFilters
    evaluation: EvaluationMetadata
    coverage_policy: str = "direct_active_check_v1"


class CoverageRecord(BaseModel):
    id: int
    display_name: str
    classification: Classification
    linked_assets: int
    covered_assets: int
    uncovered_assets: int
    attribution: Attribution


class CoveragePage(BaseModel):
    key: CoverageKey
    classification: Classification | None
    total: int
    page: int
    page_size: int
    records: list[CoverageRecord]
    evaluation: EvaluationMetadata


class CoverageAsset(BaseModel):
    id: int
    display_name: str
    covered: bool
    attribution: Attribution


class CoverageAssetPage(BaseModel):
    key: CoverageKey
    parent_id: int
    total: int
    page: int
    page_size: int
    records: list[CoverageAsset]
    evaluation: EvaluationMetadata


def _assets():
    """Keep Asset eligibility and direct active-check coverage identical across views."""
    covered = exists(
        select(literal(1)).where(
            DataQualityCheck.asset_id == Asset.id, DataQualityCheck.status == "active"
        )
    )
    bucket = case(
        (Asset.resolved_domain_kind == "unassigned", literal(BUCKET_UNASSIGNED)),
        (Asset.resolved_domain_kind == "enterprise_shared", literal(BUCKET_SHARED)),
        else_=literal(BUCKET_DOMAIN),
    )
    return (
        select(
            Asset.id.label("asset_id"),
            func.coalesce(Asset.display_name, Asset.name).label("display_name"),
            Asset.source_system_id,
            Asset.effective_domain_id.label("domain_id"),
            bucket.label("bucket"),
            covered.label("covered"),
        )
        .select_from(Asset)
        .outerjoin(SourceSystem, SourceSystem.id == Asset.source_system_id)
        .where(Asset.status.in_(("active", "deprecated", "missing")))
        .subquery("eligible_coverage_assets")
    )


def cde_coverage_links(domain_id: int):
    """Use established CDE links, limited to physical Assets owned by this Domain."""
    assets = _assets()
    scoped = select(assets).where(assets.c.domain_id == domain_id).subquery()
    return _links(PARENT_KEYS[0], scoped, approved_only=False)


def _links(key: CoverageKey, assets, *, approved_only: bool = True):
    """Resolve distinct eligible Asset IDs for each real parent association."""
    if key == PARENT_KEYS[0]:
        return (
            select(
                CriticalDataElement.id.label("parent_id"),
                assets.c.asset_id,
                assets.c.covered,
            )
            .select_from(CriticalDataElement)
            .join(BusinessTerm, BusinessTerm.id == CriticalDataElement.business_term_id)
            .join(
                DataProductBusinessTerm,
                DataProductBusinessTerm.business_term_id == BusinessTerm.id,
            )
            .join(
                DataProduct, DataProduct.id == DataProductBusinessTerm.data_product_id
            )
            .join(DataProductAsset, DataProductAsset.data_product_id == DataProduct.id)
            .join(assets, assets.c.asset_id == DataProductAsset.asset_id)
            .where(
                *([CriticalDataElement.status == "APPROVED"] if approved_only else []),
                BusinessTerm.current.is_(True),
                BusinessTerm.archived.is_(False),
                DataProductBusinessTerm.state == "published",
                BusinessTerm.published_revision_id.is_not(None),
                DataProduct.status == "published",
            )
            .distinct()
            .subquery("cde_coverage_links")
        )
    if key == PARENT_KEYS[1]:
        return (
            select(
                DataProductAsset.data_product_id.label("parent_id"),
                assets.c.asset_id,
                assets.c.covered,
            )
            .join(assets, assets.c.asset_id == DataProductAsset.asset_id)
            .distinct()
            .subquery("product_coverage_links")
        )
    return (
        select(
            assets.c.source_system_id.label("parent_id"),
            assets.c.asset_id,
            assets.c.covered,
        )
        .where(assets.c.source_system_id.is_not(None))
        .distinct()
        .subquery("source_coverage_links")
    )


def _parents(key: CoverageKey, assets):
    """Count associated Assets before grouping parents, preventing join multiplication."""
    links = _links(key, assets)
    counts = (
        select(
            links.c.parent_id,
            func.count().label("linked_assets"),
            func.sum(case((links.c.covered, 1), else_=0)).label("covered_assets"),
        )
        .group_by(links.c.parent_id)
        .subquery("parent_asset_counts")
    )
    if key == PARENT_KEYS[0]:
        base = (
            select(
                CriticalDataElement.id.label("entity_id"),
                BusinessTerm.name.label("display_name"),
                CriticalDataElement.data_domain_id.label("domain_id"),
                case(
                    (
                        CriticalDataElement.data_domain_id.is_(None),
                        literal(BUCKET_SHARED),
                    ),
                    else_=literal(BUCKET_DOMAIN),
                ).label("bucket"),
            )
            .join(BusinessTerm, BusinessTerm.id == CriticalDataElement.business_term_id)
            .where(
                CriticalDataElement.status == "APPROVED",
                BusinessTerm.current.is_(True),
                BusinessTerm.archived.is_(False),
            )
        ).subquery("coverage_cde_base")
    elif key == PARENT_KEYS[1]:
        base = (
            select(
                DataProduct.id.label("entity_id"),
                DataProduct.name.label("display_name"),
                DataProduct.domain_id,
                literal(BUCKET_DOMAIN).label("bucket"),
            ).where(DataProduct.status == "published")
        ).subquery("coverage_product_base")
    else:
        base = (
            select(
                SourceSystem.id.label("entity_id"),
                SourceSystem.name.label("display_name"),
                SourceSystem.data_domain_id.label("domain_id"),
                case(
                    (SourceSystem.data_domain_id.is_(None), literal(BUCKET_SHARED)),
                    else_=literal(BUCKET_DOMAIN),
                ).label("bucket"),
            )
        ).subquery("coverage_source_base")
    linked = func.coalesce(counts.c.linked_assets, 0)
    covered = func.coalesce(counts.c.covered_assets, 0)
    classification = case(
        (linked == 0, literal("unmapped")),
        (covered == linked, literal("fully_covered")),
        (covered == 0, literal("uncovered")),
        else_=literal("partially_covered"),
    )
    statement = select(
        base.c.entity_id,
        base.c.display_name,
        base.c.domain_id,
        base.c.bucket,
        linked.label("linked_assets"),
        covered.label("covered_assets"),
        classification.label("classification"),
    ).outerjoin(counts, counts.c.parent_id == base.c.entity_id)
    if key == PARENT_KEYS[2]:
        statement = statement.where(linked > 0)
    return statement.subquery("coverage_parents")


def _population(key: CoverageKey):
    """Expose Asset and parent measurements through one classification shape."""
    assets = _assets()
    if key == "data_assets_without_active_checks":
        return (
            select(
                assets.c.asset_id.label("entity_id"),
                assets.c.display_name,
                assets.c.domain_id,
                assets.c.bucket,
                literal(1).label("linked_assets"),
                case((assets.c.covered, 1), else_=0).label("covered_assets"),
                case(
                    (assets.c.covered, literal("fully_covered")),
                    else_=literal("uncovered"),
                ).label("classification"),
            )
        ).subquery("asset_coverage_population")
    return _parents(key, assets)


def _metric(key: CoverageKey, values: dict[str, int]) -> CoverageMetric:
    """Keep unmapped records outside the eligible mapped denominator."""
    fully = values.get("fully_covered", 0)
    partial = values.get("partially_covered", 0)
    uncovered = values.get("uncovered", 0)
    unmapped = values.get("unmapped", 0)
    denominator = fully + partial + uncovered
    numerator = partial + uncovered
    percentage, status = _percentage(numerator, denominator)
    return CoverageMetric(
        key=key,
        numerator=numerator,
        denominator=denominator,
        percentage=percentage,
        percentage_status=status,
        fully_covered=fully,
        partially_covered=partial,
        uncovered=uncovered,
        unmapped=unmapped,
    )


def overview(
    db: Session,
    actor: Principal,
    *,
    domain_ids: list[int] | None,
    domain_scope: Literal["direct", "descendants"],
    include_enterprise_shared: bool | None,
    include_unassigned: bool | None,
) -> CoverageOverview:
    """Evaluate all coverage families in the caller's existing repeatable-read scope."""
    authorize_evaluation(actor)
    establish_snapshot(db)
    started = datetime.now(UTC)
    scope, domains = _resolve_scope(
        db, domain_ids, domain_scope, include_enterprise_shared, include_unassigned
    )
    identities: list[tuple[str, int | None]] = [
        (BUCKET_DOMAIN, identity) for identity in scope.domain_ids
    ]
    if scope.include_enterprise_shared:
        identities.append((BUCKET_SHARED, None))
    if scope.include_unassigned:
        identities.append((BUCKET_UNASSIGNED, None))
    counts: dict[CoverageKey, dict[tuple[str, int | None], dict[str, int]]] = {}
    for definition in DEFINITIONS:
        population = _population(definition.key)
        filtered = apply_scope(
            select(
                population.c.domain_id, population.c.bucket, population.c.classification
            ),
            population,
            scope.query_scope(),
        ).subquery()
        groups = db.execute(
            select(
                filtered.c.domain_id,
                filtered.c.bucket,
                filtered.c.classification,
                func.count().label("record_count"),
            ).group_by(
                filtered.c.domain_id, filtered.c.bucket, filtered.c.classification
            )
        ).all()
        per_bucket: dict[tuple[str, int | None], dict[str, int]] = {}
        for group in groups:
            per_bucket.setdefault((group.bucket, group.domain_id), {})[
                group.classification
            ] = int(group.record_count)
        counts[definition.key] = per_bucket
    rows = [
        CoverageRow(
            attribution=_attribution(bucket, identity, domains),
            metrics=[
                _metric(
                    definition.key, counts[definition.key].get((bucket, identity), {})
                )
                for definition in DEFINITIONS
            ],
        )
        for bucket, identity in identities
    ]
    summary = [
        _metric(
            definition.key,
            {
                classification: sum(
                    counts[definition.key].get(identity, {}).get(classification, 0)
                    for identity in identities
                )
                for classification in (
                    "fully_covered",
                    "partially_covered",
                    "uncovered",
                    "unmapped",
                )
            },
        )
        for definition in DEFINITIONS
    ]
    return CoverageOverview(
        definitions=DEFINITIONS,
        summary=summary,
        rows=rows,
        filters=CoverageFilters(
            requested_domain_ids=list(scope.requested_domain_ids),
            domain_scope=scope.domain_scope,
            resolved_domain_ids=list(scope.domain_ids),
            include_enterprise_shared=scope.include_enterprise_shared,
            include_unassigned=scope.include_unassigned,
            kpi_keys=[definition.key for definition in DEFINITIONS],
        ),
        evaluation=_evaluation(started, started.date()),
    )


def records(
    db: Session,
    actor: Principal,
    key: CoverageKey,
    *,
    domain_ids: list[int] | None,
    domain_scope: Literal["direct", "descendants"],
    include_enterprise_shared: bool | None,
    include_unassigned: bool | None,
    domain_id: int | None,
    bucket: Literal["enterprise_shared", "unassigned"] | None,
    classification: Classification | None,
    gaps_only: bool,
    page: int,
    page_size: int,
) -> CoveragePage:
    """Page the same scoped parent classifications used by overview aggregates."""
    authorize_evaluation(actor)
    establish_snapshot(db)
    started = datetime.now(UTC)
    scope, domains = _resolve_scope(
        db, domain_ids, domain_scope, include_enterprise_shared, include_unassigned
    )
    if domain_id is not None:
        if domain_id not in scope.domain_ids:
            raise HTTPException(422, "Target domain is outside the resolved scope")
        query_scope = QueryScope((domain_id,), False, False)
    elif bucket is not None:
        if (bucket == BUCKET_SHARED and not scope.include_enterprise_shared) or (
            bucket == BUCKET_UNASSIGNED and not scope.include_unassigned
        ):
            raise HTTPException(422, "Target bucket is outside the resolved scope")
        query_scope = QueryScope(
            (), bucket == BUCKET_SHARED, bucket == BUCKET_UNASSIGNED
        )
    else:
        query_scope = scope.query_scope()
    population = _population(key)
    filtered = apply_scope(select(*population.c), population, query_scope).subquery()
    statement = select(*filtered.c)
    if classification is not None:
        statement = statement.where(filtered.c.classification == classification)
    elif gaps_only:
        statement = statement.where(
            filtered.c.classification.in_(("partially_covered", "uncovered"))
        )
    statement = statement.subquery("coverage_records_filtered")
    total = int(db.scalar(select(func.count()).select_from(statement)) or 0)
    rows = db.execute(
        select(statement)
        .order_by(statement.c.display_name, statement.c.entity_id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return CoveragePage(
        key=key,
        classification=classification,
        total=total,
        page=page,
        page_size=page_size,
        records=[
            CoverageRecord(
                id=row.entity_id,
                display_name=row.display_name,
                classification=row.classification,
                linked_assets=row.linked_assets,
                covered_assets=row.covered_assets,
                uncovered_assets=row.linked_assets - row.covered_assets,
                attribution=_attribution(row.bucket, row.domain_id, domains),
            )
            for row in rows
        ],
        evaluation=_evaluation(started, started.date()),
    )


def parent_assets(
    db: Session,
    actor: Principal,
    key: CoverageKey,
    parent_id: int,
    *,
    covered: bool | None,
    page: int,
    page_size: int,
) -> CoverageAssetPage:
    """Show bounded direct linked Asset evidence for a selected parent."""
    authorize_evaluation(actor)
    establish_snapshot(db)
    started = datetime.now(UTC)
    assets = _assets()
    links = _links(key, assets)
    statement = (
        select(
            assets.c.asset_id,
            assets.c.display_name,
            assets.c.covered,
            assets.c.bucket,
            assets.c.domain_id,
        )
        .join(links, links.c.asset_id == assets.c.asset_id)
        .where(links.c.parent_id == parent_id)
    )
    if covered is not None:
        statement = statement.where(assets.c.covered.is_(covered))
    filtered = statement.subquery("parent_coverage_assets")
    total = int(db.scalar(select(func.count()).select_from(filtered)) or 0)
    rows = db.execute(
        select(filtered)
        .order_by(filtered.c.display_name, filtered.c.asset_id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    domain_ids = {row.domain_id for row in rows if row.domain_id is not None}
    domain_rows = (
        db.execute(
            select(Domain.id, Domain.name, Domain.parent_domain_id).where(
                Domain.id.in_(domain_ids)
            )
        ).all()
        if domain_ids
        else []
    )
    names = {row.id: row.name for row in domain_rows}
    from app.data_management_maturity.service import DomainInfo

    domains = {
        row.id: DomainInfo(
            row.id, row.name, row.parent_domain_id, names.get(row.parent_domain_id)
        )
        for row in domain_rows
    }
    return CoverageAssetPage(
        key=key,
        parent_id=parent_id,
        total=total,
        page=page,
        page_size=page_size,
        records=[
            CoverageAsset(
                id=row.asset_id,
                display_name=row.display_name,
                covered=bool(row.covered),
                attribution=_attribution(row.bucket, row.domain_id, domains),
            )
            for row in rows
        ],
        evaluation=_evaluation(started, started.date()),
    )
