"""Read-only, relationship-backed Data Quality governance findings for MCP."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, func, or_, select, true
from sqlalchemy.orm import Session

from app.application_domains import scope as application_domain_scope
from app.application_domains.model import ApplicationDomain
from app.assets.model import Asset
from app.authorization.principal import AgentPrincipal, Principal
from app.business_terms.models.term import BusinessTerm
from app.critical_data_elements.enums import CDEStatus, Criticality
from app.critical_data_elements.model import CriticalDataElement
from app.data_management_maturity import service as maturity_service
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductBusinessTerm,
    DataProductUseCase,
)
from app.data_quality import scoring
from app.data_quality.model import (
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.data_quality.schemas import DataQualityProductAssessment
from app.data_quality.service import (
    PRODUCT_LOW_QUALITY_SELECTION_POLICY,
    matches_low_quality_product,
    read_product_assessments,
)
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.glossaries.repository import restrict_to_visible
from app.mcp import service as mcp_service
from app.source_systems.model import SourceSystem
from app.use_cases.model import UseCase
from app.users.model import User

MAX_EVALUATED_ENTITIES = 5000
MAX_PAGE_SIZE = 50
MAX_RELATED_REFERENCES = 10
RELATED_REFERENCE_FIELDS = (
    "associated_business_terms",
    "associated_products",
    "unassessed_products",
    "associated_assets",
    "lowest_scoring_assets",
    "relevant_assets",
    "relevant_checks",
    "critical_failures",
)


class InsightInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    data_domain_id: int | None = Field(default=None, gt=0)
    domain_ids: list[int] | None = Field(default=None, min_length=1, max_length=100)
    include_enterprise_shared: bool | None = None
    limit: int = Field(default=25, ge=1, le=MAX_PAGE_SIZE)
    offset: int = Field(default=0, ge=0)


class CDEWithoutChecksInput(InsightInput):
    criticality: Criticality | None = None


class ProductsWithoutCoverageInput(InsightInput):
    data_product_id: int | None = Field(
        default=None,
        gt=0,
        description="Exact Product root filter; intersects domain and owner filters.",
    )
    owner_id: int | None = Field(default=None, gt=0)


class ProductsWithLowQualityInput(InsightInput):
    data_product_id: int | None = Field(
        default=None,
        gt=0,
        description="Exact Product root filter; intersects analytical domain scope.",
    )
    maximum_score: Decimal = Field(
        default=Decimal("80"),
        ge=0,
        le=100,
        description="Select known scores strictly below this percentage, plus critical Red overrides; ignored with an explicit RAG selector.",
    )
    rag_status: Literal["green", "amber", "red", "unknown"] | None = Field(
        default=None,
        description="Explicit status replaces numeric/critical selection; unknown assessments are always excluded, including unknown selection.",
    )
    minimum_coverage: Decimal | None = Field(
        default=None,
        ge=0,
        le=100,
        description="Inclusive minimum mean per-Asset evidence coverage percentage; applies to critical findings and explicit status selectors too.",
    )


class SourceSystemsWithoutChecksInput(InsightInput):
    application_domain_id: int | None = Field(default=None, gt=0)
    include_shared: bool = True


class UseCasesAtQualityRiskInput(InsightInput):
    data_product_id: int | None = Field(
        default=None,
        gt=0,
        description="Investigate risk from only this associated Product; Use Case domain filters still apply.",
    )
    rag_status: list[Literal["red", "amber"]] = Field(
        default_factory=lambda: ["red", "amber"], min_length=1, max_length=2
    )
    maximum_score: Decimal | None = Field(default=None, ge=0, le=100)


InsightEntityType = Literal[
    "critical_data_element",
    "business_term",
    "data_product",
    "source_system",
    "use_case",
    "data_asset",
]
InsightSeverity = Literal["low", "medium", "high", "critical"]
InsightFinding = Literal[
    "unresolved_asset_mapping",
    "no_active_checks",
    "partial_active_check_coverage",
    "low_quality",
    "potential_quality_risk",
    "unassessed_quality_coverage",
]


class QualityRelatedEntity(BaseModel):
    entity_type: InsightEntityType | Literal["data_quality_check"]
    entity_id: int
    name: str
    url: str | None = None


class DataQualityInsightItem(BaseModel):
    entity_type: InsightEntityType
    entity_id: int
    name: str
    url: str
    finding_type: InsightFinding
    severity: InsightSeverity
    data_domain_id: int | None = None
    data_domain_name: str | None = None
    owner_id: int | None = None
    owner_name: str | None = None
    criticality: str | None = None
    total_assets: int = 0
    assets_with_checks: int = 0
    assets_without_checks: int = 0
    active_check_count: int = 0
    coverage: Decimal | None = None
    quality_score: Decimal | None = None
    rag_status: Literal["green", "amber", "red", "unknown"] | None = None
    assessment_coverage: Decimal | None = None
    assessed_at: datetime | None = None
    reason: str
    recommendation: str
    associated_business_terms: list[QualityRelatedEntity] = Field(default_factory=list)
    associated_products: list[QualityRelatedEntity] = Field(default_factory=list)
    unassessed_products: list[QualityRelatedEntity] = Field(default_factory=list)
    associated_assets: list[QualityRelatedEntity] = Field(default_factory=list)
    lowest_scoring_assets: list[QualityRelatedEntity] = Field(default_factory=list)
    relevant_assets: list[QualityRelatedEntity] = Field(default_factory=list)
    relevant_checks: list[QualityRelatedEntity] = Field(default_factory=list)
    critical_failures: list[QualityRelatedEntity] = Field(default_factory=list)
    related_entities_truncated: bool = False


class DataQualityInsightSummary(BaseModel):
    total_entities_evaluated: int
    findings: int
    coverage_gaps: int
    quality_risks: int
    entities_without_assets: int = 0
    entities_with_checks_without_valid_results: int = 0
    partial_coverage: int = 0


class DataQualityInsightPagination(BaseModel):
    limit: int
    offset: int
    total: int
    has_more: bool


class DataQualityInsightPage(BaseModel):
    summary: DataQualityInsightSummary
    items: list[DataQualityInsightItem]
    pagination: DataQualityInsightPagination
    limitations: list[str]


def _authorize(actor: Principal) -> None:
    """Keep these enterprise findings behind the maturity-read capability."""
    maturity_service.authorize_evaluation(actor)
    if (
        isinstance(actor, AgentPrincipal)
        and "data_management_maturity:enterprise_read" not in actor.permissions
    ):
        raise HTTPException(
            403, "An explicit enterprise Data Quality insight grant is required"
        )


def _finish(
    items: list[DataQualityInsightItem],
    *,
    evaluated: int,
    limit: int,
    offset: int,
    without_assets: int = 0,
    without_valid_results: int = 0,
    partial: int = 0,
) -> DataQualityInsightPage:
    bounded_items: list[DataQualityInsightItem] = []
    related_truncated = False
    for item in items:
        updates = {
            field_name: getattr(item, field_name)[:MAX_RELATED_REFERENCES]
            for field_name in RELATED_REFERENCE_FIELDS
            if len(getattr(item, field_name)) > MAX_RELATED_REFERENCES
        }
        related_truncated |= bool(updates)
        bounded_items.append(
            item.model_copy(
                update={
                    **updates,
                    "related_entities_truncated": bool(updates),
                }
            )
        )
    items = bounded_items
    total = len(items)
    return DataQualityInsightPage(
        summary=DataQualityInsightSummary(
            total_entities_evaluated=evaluated,
            findings=total,
            coverage_gaps=sum(
                item.finding_type
                in {
                    "unresolved_asset_mapping",
                    "no_active_checks",
                    "partial_active_check_coverage",
                    "unassessed_quality_coverage",
                }
                or bool(item.unassessed_products)
                for item in items
            ),
            quality_risks=sum(
                item.finding_type in {"low_quality", "potential_quality_risk"}
                for item in items
            ),
            entities_without_assets=without_assets,
            entities_with_checks_without_valid_results=without_valid_results,
            partial_coverage=partial,
        ),
        items=items[offset : offset + limit],
        pagination=DataQualityInsightPagination(
            limit=limit,
            offset=offset,
            total=total,
            has_more=offset + limit < total,
        ),
        limitations=[
            "Current catalogue and current assessment state only; no historical trend is evaluated.",
            "A Data Quality finding is evidence of a coverage gap or measured quality state, not proof of business impact.",
        ]
        + (
            [
                "Related entity references are capped at 10 per section per finding; visit the linked entity for complete relationships."
            ]
            if related_truncated
            else []
        ),
    )


def _check_counts(db: Session, asset_ids: list[int]) -> dict[int, int]:
    if not asset_ids:
        return {}
    return dict(
        db.execute(
            select(DataQualityCheck.asset_id, func.count(DataQualityCheck.id))
            .where(
                DataQualityCheck.asset_id.in_(asset_ids),
                DataQualityCheck.status == "active",
            )
            .group_by(DataQualityCheck.asset_id)
        ).all()
    )


def _products(
    db: Session,
    *,
    data_domain_id: int | None,
    domain_ids: list[int] | None = None,
    owner_id: int | None = None,
    data_product_id: int | None = None,
) -> list[DataProduct]:
    statement = select(DataProduct)
    # Exact selection narrows the existing root population before evaluation.
    if data_product_id is not None:
        statement = statement.where(DataProduct.id == data_product_id)
    if data_domain_id is not None:
        statement = statement.where(DataProduct.domain_id == data_domain_id)
    elif domain_ids is not None:
        statement = statement.where(DataProduct.domain_id.in_(domain_ids))
    if owner_id is not None:
        statement = statement.where(DataProduct.data_product_owner_id == owner_id)
    rows = list(db.scalars(statement.order_by(DataProduct.name, DataProduct.id)))
    if len(rows) > MAX_EVALUATED_ENTITIES:
        raise HTTPException(
            503, "Narrow the Data Domain to evaluate this catalogue safely"
        )
    return rows


def _product_assessments(
    db: Session, product_ids: list[int]
) -> dict[int, DataQualityProductAssessment]:
    # Read-only callers share the Product scoring projection without persisting refreshes.
    assessments: dict[int, DataQualityProductAssessment] = {}
    for start in range(0, len(product_ids), 100):
        assessments.update(
            read_product_assessments(
                db, product_ids[start : start + 100], recalculate=False
            )
        )
    return assessments


def _asset_ref(asset_id: int, name: str) -> QualityRelatedEntity:
    return QualityRelatedEntity(
        entity_type="data_asset",
        entity_id=asset_id,
        name=name,
        url=mcp_service.marketplace_url("data_asset", asset_id),
    )


def _product_ref(product: DataProduct) -> QualityRelatedEntity:
    return QualityRelatedEntity(
        entity_type="data_product",
        entity_id=product.id,
        name=product.name,
        url=mcp_service.marketplace_url("data_product", product.id),
    )


def _owner_labels(
    db: Session, owner_ids: set[int | None]
) -> dict[int, tuple[int, str]]:
    resolved_ids = {owner_id for owner_id in owner_ids if owner_id is not None}
    if not resolved_ids:
        return {}
    labels: dict[int, tuple[int, str]] = {}
    for user in db.scalars(select(User).where(User.id.in_(resolved_ids))):
        display_name = user.display_name or " ".join(
            part for part in (user.firstname, user.lastname) if part
        )
        labels[user.id] = (user.id, display_name or user.username)
    return labels


def _owner_name(
    owner_labels: dict[int, tuple[int, str]], owner_id: int | None
) -> str | None:
    return (
        owner_labels[owner_id][1]
        if owner_id is not None and owner_id in owner_labels
        else None
    )


def _domain_names(db: Session, domain_ids: set[int]) -> dict[int, str]:
    if not domain_ids:
        return {}
    return {
        domain.id: domain.name
        for domain in db.scalars(select(Domain).where(Domain.id.in_(domain_ids)))
    }


def _cde_rows(
    db: Session, actor: Principal, data: CDEWithoutChecksInput
) -> list[tuple[CriticalDataElement, BusinessTerm]]:
    statement = (
        select(CriticalDataElement, BusinessTerm)
        .join(BusinessTerm, BusinessTerm.id == CriticalDataElement.business_term_id)
        .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
        .where(CriticalDataElement.status != CDEStatus.RETIRED)
    )
    statement = restrict_to_visible(statement, actor)
    if isinstance(actor, AgentPrincipal):
        statement = statement.where(
            CriticalDataElement.data_domain_id == actor.domain_id,
            Glossary.status == "public",
        )
    if data.data_domain_id is not None:
        statement = statement.where(
            CriticalDataElement.data_domain_id == data.data_domain_id
        )
    elif data.domain_ids is not None:
        domain_clause = CriticalDataElement.data_domain_id.in_(data.domain_ids)
        if data.include_enterprise_shared:
            domain_clause = or_(
                domain_clause, CriticalDataElement.data_domain_id.is_(None)
            )
        statement = statement.where(domain_clause)
    elif data.include_enterprise_shared is False:
        statement = statement.where(CriticalDataElement.data_domain_id.is_not(None))
    if data.criticality is not None:
        statement = statement.where(CriticalDataElement.criticality == data.criticality)
    rows = [
        (cde, term)
        for cde, term in db.execute(
            statement.order_by(BusinessTerm.name, CriticalDataElement.id)
        )
    ]
    if len(rows) > MAX_EVALUATED_ENTITIES:
        raise HTTPException(
            503, "Narrow the Data Domain to evaluate this catalogue safely"
        )
    return rows


def get_cdes_without_quality_checks(
    db: Session, actor: Principal, data: CDEWithoutChecksInput
) -> DataQualityInsightPage:
    """Find non-retired CDEs whose represented Product Assets have no active checks."""
    _authorize(actor)
    cdes = _cde_rows(db, actor, data)
    owner_labels = _owner_labels(
        db, {cde.owner_id for cde, _term in cdes if cde.owner_id is not None}
    )
    domain_names = _domain_names(
        db,
        {cde.data_domain_id for cde, _term in cdes if cde.data_domain_id is not None},
    )
    cde_ids = [cde.id for cde, _term in cdes]
    assets_by_cde: dict[int, dict[int, Asset]] = {identity: {} for identity in cde_ids}
    if cde_ids:
        rows = db.execute(
            select(CriticalDataElement.id, Asset)
            .join(
                DataProductBusinessTerm,
                and_(
                    DataProductBusinessTerm.business_term_id
                    == CriticalDataElement.business_term_id,
                    DataProductBusinessTerm.state == "published",
                ),
            )
            .join(
                DataProductAsset,
                DataProductAsset.data_product_id
                == DataProductBusinessTerm.data_product_id,
            )
            .join(Asset, Asset.id == DataProductAsset.asset_id)
            .where(CriticalDataElement.id.in_(cde_ids))
            .order_by(CriticalDataElement.id, Asset.id)
        )
        for cde_id, asset in rows:
            assets_by_cde[cde_id][asset.id] = asset
    all_asset_ids = list(
        dict.fromkeys(
            asset.id for assets in assets_by_cde.values() for asset in assets.values()
        )
    )
    check_counts = _check_counts(db, all_asset_ids)
    findings: list[DataQualityInsightItem] = []
    for cde, term in cdes:
        assets = list(assets_by_cde[cde.id].values())
        with_checks = [asset for asset in assets if check_counts.get(asset.id, 0) > 0]
        if with_checks:
            continue
        unresolved = not assets
        severity: InsightSeverity = (
            "critical"
            if cde.criticality == Criticality.CRITICAL
            else "high"
            if cde.criticality == Criticality.HIGH
            else "medium"
        )
        findings.append(
            DataQualityInsightItem(
                entity_type="critical_data_element",
                entity_id=cde.id,
                name=term.name,
                url=mcp_service.marketplace_url("critical_data_element", cde.id),
                finding_type="unresolved_asset_mapping"
                if unresolved
                else "no_active_checks",
                severity=severity,
                data_domain_id=cde.data_domain_id,
                data_domain_name=(
                    domain_names.get(cde.data_domain_id)
                    if cde.data_domain_id is not None
                    else "Enterprise"
                ),
                owner_id=cde.owner_id,
                owner_name=owner_labels.get(cde.owner_id, (cde.owner_id, None))[1]
                if cde.owner_id is not None
                else None,
                criticality=cde.criticality.value,
                total_assets=len(assets),
                assets_with_checks=0,
                assets_without_checks=len(assets),
                coverage=Decimal("0.00") if assets else None,
                reason=(
                    "No eligible Assets are represented through published Business Term–Data Product links."
                    if unresolved
                    else "None of the associated Assets has an active Data Quality Check."
                ),
                recommendation=(
                    "Resolve the Business Term and Data Product mapping before assessing Data Quality coverage."
                    if unresolved
                    else "Define Data Quality Checks for the physical Assets associated with this Critical Data Element."
                ),
                associated_business_terms=[
                    QualityRelatedEntity(
                        entity_type="business_term",
                        entity_id=term.id,
                        name=term.name,
                        url=mcp_service.marketplace_url("business_term", term.id),
                    )
                ],
                associated_assets=[
                    _asset_ref(asset.id, asset.display_name or asset.name)
                    for asset in assets
                ],
            )
        )
    findings.sort(
        key=lambda item: (
            -_severity_rank(item.severity),
            item.name.casefold(),
            item.entity_id,
        )
    )
    return _finish(
        findings,
        evaluated=len(cdes),
        limit=data.limit,
        offset=data.offset,
        without_assets=sum(
            item.finding_type == "unresolved_asset_mapping" for item in findings
        ),
    )


def _severity_rank(severity: InsightSeverity) -> int:
    return {"low": 1, "medium": 2, "high": 3, "critical": 4}[severity]


def _product_context(
    db: Session, products: list[DataProduct]
) -> tuple[
    dict[int, DataQualityProductAssessment],
    dict[int, int],
]:
    product_ids = [product.id for product in products]
    assessments = _product_assessments(db, product_ids)
    all_asset_ids = list(
        dict.fromkeys(
            asset.asset.id
            for assessment in assessments.values()
            for asset in assessment.assets
        )
    )
    check_counts = _check_counts(db, all_asset_ids)
    return assessments, check_counts


def _check_evidence(
    db: Session,
    asset_ids: list[int],
    *,
    now: datetime | None = None,
) -> dict[
    int,
    tuple[
        QualityRelatedEntity,
        list[QualityRelatedEntity],
        list[QualityRelatedEntity],
    ],
]:
    if not asset_ids:
        return {}
    current_time = now or datetime.now(UTC).replace(tzinfo=None)
    if current_time.tzinfo is not None:
        current_time = current_time.astimezone(UTC).replace(tzinfo=None)
    rows = db.execute(
        select(DataQualityCheck, Asset, DataQualityResult, DataQualityExecution)
        .join(Asset, Asset.id == DataQualityCheck.asset_id)
        .join(
            DataQualityResult,
            and_(
                DataQualityResult.check_id == DataQualityCheck.id,
                DataQualityResult.record_status == "current",
            ),
            isouter=True,
        )
        .join(
            DataQualityExecution,
            DataQualityExecution.id == DataQualityResult.execution_id,
            isouter=True,
        )
        .where(
            DataQualityCheck.asset_id.in_(asset_ids),
            DataQualityCheck.status == "active",
        )
        .order_by(DataQualityCheck.name, DataQualityCheck.id)
    )
    evidence: dict[
        int,
        tuple[
            QualityRelatedEntity,
            list[QualityRelatedEntity],
            list[QualityRelatedEntity],
        ],
    ] = {}
    for check, asset, result, execution in rows:
        if (
            result is None
            or execution is None
            or execution.execution_status != "completed"
            or result.outcome not in {"fail", "warn"}
        ):
            continue
        interval = check.freshness_interval_hours or scoring.DEFAULT_FRESHNESS_HOURS
        if result.executed_at < current_time - timedelta(hours=interval):
            continue
        entry = evidence.setdefault(
            asset.id,
            (
                _asset_ref(asset.id, asset.display_name or asset.name),
                [],
                [],
            ),
        )
        reference = QualityRelatedEntity(
            entity_type="data_quality_check",
            entity_id=check.id,
            name=f"{check.name} ({result.outcome})",
            url=mcp_service.marketplace_url("data_asset", asset.id),
        )
        entry[1].append(reference)
        if check.severity == "critical" and result.outcome == "fail":
            entry[2].append(reference)
    return evidence


def _combined_check_evidence(
    evidence: dict[
        int,
        tuple[
            QualityRelatedEntity,
            list[QualityRelatedEntity],
            list[QualityRelatedEntity],
        ],
    ],
    asset_ids: list[int],
) -> tuple[
    list[QualityRelatedEntity], list[QualityRelatedEntity], list[QualityRelatedEntity]
]:
    selected = [evidence[identity] for identity in asset_ids if identity in evidence]
    return (
        [asset for asset, _checks, _critical in selected],
        [check for _asset, checks, _critical in selected for check in checks],
        [check for _asset, _checks, critical in selected for check in critical],
    )


def get_data_products_without_quality_coverage(
    db: Session, actor: Principal, data: ProductsWithoutCoverageInput
) -> DataQualityInsightPage:
    """Separate Products with no checks from unlinked Products and unmeasured checks."""
    _authorize(actor)
    products = _products(
        db,
        data_domain_id=data.data_domain_id,
        domain_ids=data.domain_ids,
        owner_id=data.owner_id,
        data_product_id=data.data_product_id,
    )
    owner_labels = _owner_labels(
        db, {product.data_product_owner_id for product in products}
    )
    domain_names = _domain_names(db, {product.domain_id for product in products})
    assessments, check_counts = _product_context(db, products)
    no_assets = 0
    checks_without_results = 0
    findings: list[DataQualityInsightItem] = []
    for product in products:
        assessment = assessments[product.id]
        assets = assessment.assets
        if not assets:
            no_assets += 1
            continue
        asset_ids = [row.asset.id for row in assets]
        active_check_count = sum(
            check_counts.get(identity, 0) for identity in asset_ids
        )
        if not active_check_count:
            findings.append(
                DataQualityInsightItem(
                    entity_type="data_product",
                    entity_id=product.id,
                    name=product.name,
                    url=mcp_service.marketplace_url("data_product", product.id),
                    finding_type="no_active_checks",
                    severity="high",
                    data_domain_id=product.domain_id,
                    data_domain_name=domain_names.get(product.domain_id),
                    owner_id=product.data_product_owner_id,
                    owner_name=_owner_name(owner_labels, product.data_product_owner_id),
                    total_assets=len(assets),
                    assets_with_checks=0,
                    assets_without_checks=len(assets),
                    active_check_count=0,
                    coverage=Decimal("0.00"),
                    reason="The Product has associated Assets, but none has an active Data Quality Check.",
                    recommendation="Introduce Data Quality Checks for the physical Assets underpinning this Data Product.",
                    associated_assets=[
                        _asset_ref(row.asset.id, row.asset.name) for row in assets
                    ],
                )
            )
            continue
        if not any(
            asset.passed_checks
            + asset.warned_checks
            + asset.failed_checks
            + asset.error_checks
            > 0
            for asset in assets
        ):
            checks_without_results += 1
    findings.sort(key=lambda item: (item.name.casefold(), item.entity_id))
    return _finish(
        findings,
        evaluated=len(products),
        limit=data.limit,
        offset=data.offset,
        without_assets=no_assets,
        without_valid_results=checks_without_results,
    )


def get_data_products_with_low_quality(
    db: Session, actor: Principal, data: ProductsWithLowQualityInput
) -> DataQualityInsightPage:
    """Use the established Product assessment projection and its critical-failure RAG."""
    _authorize(actor)
    products = _products(
        db,
        data_domain_id=data.data_domain_id,
        domain_ids=data.domain_ids,
        data_product_id=data.data_product_id,
    )
    owner_labels = _owner_labels(
        db, {product.data_product_owner_id for product in products}
    )
    domain_names = _domain_names(db, {product.domain_id for product in products})
    assessments, check_counts = _product_context(db, products)
    selected: list[tuple[DataProduct, DataQualityProductAssessment]] = []
    for product in products:
        assessment = assessments[product.id]
        if not matches_low_quality_product(
            assessment,
            maximum_score=data.maximum_score,
            rag_status=data.rag_status,
            minimum_coverage=data.minimum_coverage,
        ):
            continue
        selected.append((product, assessment))

    all_asset_ids = list(
        dict.fromkeys(
            row.asset.id
            for _product, assessment in selected
            for row in assessment.assets
        )
    )
    check_evidence = _check_evidence(db, all_asset_ids)
    findings: list[DataQualityInsightItem] = []
    for product, assessment in selected:
        ordered_assets = sorted(
            assessment.assets,
            key=lambda row: (
                row.score is None,
                row.score if row.score is not None else Decimal("0"),
                row.asset.id,
            ),
        )
        lowest = [
            _asset_ref(row.asset.id, row.asset.name) for row in ordered_assets[:3]
        ]
        relevant_assets, relevant_checks, critical_failures = _combined_check_evidence(
            check_evidence, [row.asset.id for row in assessment.assets]
        )
        findings.append(
            DataQualityInsightItem(
                entity_type="data_product",
                entity_id=product.id,
                name=product.name,
                url=mcp_service.marketplace_url("data_product", product.id),
                finding_type="low_quality",
                severity="critical"
                if critical_failures
                else "high"
                if assessment.rag_status == "red"
                else "medium",
                data_domain_id=product.domain_id,
                data_domain_name=domain_names.get(product.domain_id),
                owner_id=product.data_product_owner_id,
                owner_name=_owner_name(owner_labels, product.data_product_owner_id),
                total_assets=assessment.total_assets,
                assets_with_checks=sum(
                    check_counts.get(row.asset.id, 0) > 0 for row in assessment.assets
                ),
                assets_without_checks=sum(
                    check_counts.get(row.asset.id, 0) == 0 for row in assessment.assets
                ),
                active_check_count=sum(
                    check_counts.get(row.asset.id, 0) for row in assessment.assets
                ),
                coverage=assessment.asset_coverage,
                quality_score=assessment.score,
                rag_status=assessment.rag_status,
                assessment_coverage=assessment.coverage,
                assessed_at=assessment.assessed_at,
                reason=(
                    "A critical check failure overrides the numerical score."
                    if critical_failures
                    else f"The current Product assessment is {assessment.rag_status} at {assessment.score}%."
                ),
                recommendation="Investigate the lowest-scoring Assets and current failed or warning checks.",
                associated_assets=[
                    _asset_ref(row.asset.id, row.asset.name)
                    for row in assessment.assets
                ],
                lowest_scoring_assets=lowest,
                relevant_assets=relevant_assets,
                relevant_checks=relevant_checks,
                critical_failures=critical_failures,
            )
        )
    findings.sort(
        key=lambda item: (
            -_severity_rank(item.severity),
            item.quality_score if item.quality_score is not None else Decimal("101"),
            item.name.casefold(),
            item.entity_id,
        )
    )
    page = _finish(
        findings,
        evaluated=len(products),
        limit=data.limit,
        offset=data.offset,
    )
    # Version the changed selection population without changing the public response schema.
    page.limitations.append(
        f"Selection policy {PRODUCT_LOW_QUALITY_SELECTION_POLICY}: known scores strictly below maximum_score or critical Red (including null-score Red); explicit RAG replaces this selection, unknown is excluded, and minimum evidence coverage always applies."
    )
    return page


def get_source_systems_without_quality_checks(
    db: Session, actor: Principal, data: SourceSystemsWithoutChecksInput
) -> DataQualityInsightPage:
    """Evaluate direct active Asset membership, including explicit shared Sources."""
    _authorize(actor)
    statement = select(SourceSystem)
    if data.data_domain_id is not None:
        domain_clause = Asset.effective_domain_id == data.data_domain_id
        if data.include_shared:
            domain_clause = or_(domain_clause, Asset.effective_domain_id.is_(None))
        statement = statement.where(domain_clause)
    elif data.domain_ids is not None:
        domain_clause = Asset.effective_domain_id.in_(data.domain_ids)
        if data.include_shared:
            domain_clause = or_(domain_clause, Asset.effective_domain_id.is_(None))
        statement = statement.where(domain_clause)
    elif not data.include_shared:
        statement = statement.where(Asset.effective_domain_id.is_not(None))
    if data.application_domain_id is not None:
        if db.get(ApplicationDomain, data.application_domain_id) is None:
            raise HTTPException(404, "Application Domain not found")
        allowed_ids = application_domain_scope.descendant_domain_ids(
            db, {data.application_domain_id}
        )
        statement = statement.where(SourceSystem.application_domain_id.in_(allowed_ids))
    systems = list(db.scalars(statement.order_by(SourceSystem.name, SourceSystem.id)))
    if len(systems) > MAX_EVALUATED_ENTITIES:
        raise HTTPException(
            503, "Narrow the Application or Data Domain to evaluate safely"
        )
    owner_labels = _owner_labels(
        db,
        {
            system.application_owner_id
            for system in systems
            if system.application_owner_id is not None
        },
    )
    domain_names = _domain_names(
        db,
        {
            system.data_domain_id
            for system in systems
            if system.data_domain_id is not None
        },
    )
    system_ids = [system.id for system in systems]
    assets_by_system: dict[int, list[Asset]] = {identity: [] for identity in system_ids}
    if system_ids:
        for system_id, asset in db.execute(
            select(Asset.source_system_id, Asset)
            .where(
                Asset.source_system_id.in_(system_ids),
                Asset.status == "active",
            )
            .order_by(Asset.source_system_id, Asset.id)
        ):
            if system_id is not None:
                assets_by_system[system_id].append(asset)
    asset_ids = [asset.id for assets in assets_by_system.values() for asset in assets]
    check_counts = _check_counts(db, asset_ids)
    findings: list[DataQualityInsightItem] = []
    no_assets = 0
    partial = 0
    for system in systems:
        assets = assets_by_system[system.id]
        if not assets:
            no_assets += 1
            continue
        checked = sum(check_counts.get(asset.id, 0) > 0 for asset in assets)
        check_count = sum(check_counts.get(asset.id, 0) for asset in assets)
        if checked == len(assets):
            continue
        finding_type: InsightFinding = (
            "no_active_checks" if checked == 0 else "partial_active_check_coverage"
        )
        partial += finding_type == "partial_active_check_coverage"
        domain_name = (
            domain_names.get(system.data_domain_id)
            if system.data_domain_id is not None
            else None
        )
        owner = (
            owner_labels.get(system.application_owner_id)
            if system.application_owner_id is not None
            else None
        )
        owner_id = system.application_owner_id
        owner_name = owner[1] if owner is not None else None
        findings.append(
            DataQualityInsightItem(
                entity_type="source_system",
                entity_id=system.id,
                name=system.name,
                url=mcp_service.marketplace_url("source_system", system.id),
                finding_type=finding_type,
                severity="high" if checked == 0 else "medium",
                data_domain_id=system.data_domain_id,
                data_domain_name=domain_name
                or ("Enterprise shared" if system.data_domain_id is None else None),
                owner_id=owner_id,
                owner_name=owner_name,
                total_assets=len(assets),
                assets_with_checks=checked,
                assets_without_checks=len(assets) - checked,
                active_check_count=check_count,
                coverage=(Decimal(checked) * 100 / Decimal(len(assets))).quantize(
                    Decimal("0.01")
                ),
                reason=(
                    "No active Data Quality Checks cover the Source System's active Assets."
                    if checked == 0
                    else "Some active Assets in this Source System have no active Data Quality Checks."
                ),
                recommendation="Add or extend active Data Quality Checks across the uncovered Assets.",
                associated_assets=[
                    _asset_ref(asset.id, asset.display_name or asset.name)
                    for asset in assets
                ],
            )
        )
    findings.sort(
        key=lambda item: (
            item.finding_type != "no_active_checks",
            item.name.casefold(),
            item.entity_id,
        )
    )
    return _finish(
        findings,
        evaluated=len(systems),
        limit=data.limit,
        offset=data.offset,
        without_assets=no_assets,
        partial=partial,
    )


def get_use_cases_at_quality_risk(
    db: Session, actor: Principal, data: UseCasesAtQualityRiskInput
) -> DataQualityInsightPage:
    """Trace potential quality risk only across explicit Use Case–Product links."""
    _authorize(actor)
    statement = select(UseCase)
    if data.data_domain_id is not None:
        statement = statement.where(UseCase.domain_id == data.data_domain_id)
    elif data.domain_ids is not None:
        statement = statement.where(UseCase.domain_id.in_(data.domain_ids))
    # A selected Product identifies consumers without scanning unrelated Use Cases.
    if data.data_product_id is not None:
        statement = statement.where(
            UseCase.id.in_(
                select(DataProductUseCase.use_case_id).where(
                    DataProductUseCase.data_product_id == data.data_product_id
                )
            )
        )
    cases = list(db.scalars(statement.order_by(UseCase.name, UseCase.id)))
    if len(cases) > MAX_EVALUATED_ENTITIES:
        raise HTTPException(
            503, "Narrow the Data Domain to evaluate this catalogue safely"
        )
    case_ids = [use_case.id for use_case in cases]
    products_by_case: dict[int, dict[int, DataProduct]] = {
        identity: {} for identity in case_ids
    }
    if case_ids:
        for case_id, product in db.execute(
            select(DataProductUseCase.use_case_id, DataProduct)
            .join(DataProduct, DataProduct.id == DataProductUseCase.data_product_id)
            .where(DataProductUseCase.use_case_id.in_(case_ids))
            .where(
                DataProduct.id == data.data_product_id
                if data.data_product_id is not None
                else true()
            )
            .order_by(DataProductUseCase.use_case_id, DataProduct.id)
        ):
            products_by_case[case_id][product.id] = product
    linked_products = {
        product.id: product
        for products in products_by_case.values()
        for product in products.values()
    }
    assessments, check_counts = _product_context(db, list(linked_products.values()))
    owner_ids = list({case.use_case_owner_id for case in cases})
    owners = (
        {
            user.id: user
            for user in db.scalars(select(User).where(User.id.in_(owner_ids)))
        }
        if owner_ids
        else {}
    )
    domain_names = _domain_names(db, {use_case.domain_id for use_case in cases})
    risks_by_case: dict[
        int, list[tuple[DataProduct, DataQualityProductAssessment]]
    ] = {}
    unassessed_by_case: dict[int, list[DataProduct]] = {}
    risk_asset_ids: list[int] = []
    for use_case in cases:
        case_products = list(products_by_case[use_case.id].values())
        risks: list[tuple[DataProduct, DataQualityProductAssessment]] = []
        unassessed_products: list[DataProduct] = []
        for product in case_products:
            assessment = assessments[product.id]
            if _matches_use_case_risk(assessment, data):
                risks.append((product, assessment))
            if not any(
                check_counts.get(asset.asset.id, 0) > 0 for asset in assessment.assets
            ):
                unassessed_products.append(product)
        risks_by_case[use_case.id] = risks
        unassessed_by_case[use_case.id] = unassessed_products
        risk_asset_ids.extend(
            row.asset.id
            for _product, assessment in risks
            for row in assessment.assets
            if row.failed_checks or row.warned_checks
        )
    check_evidence = _check_evidence(db, list(dict.fromkeys(risk_asset_ids)))
    findings: list[DataQualityInsightItem] = []
    for use_case in cases:
        risks = risks_by_case[use_case.id]
        unassessed_products = unassessed_by_case[use_case.id]
        if not risks and not unassessed_products:
            continue
        case_asset_ids = list(
            dict.fromkeys(
                row.asset.id
                for _product, assessment in risks
                for row in assessment.assets
                if row.failed_checks or row.warned_checks
            )
        )
        relevant_assets, relevant_checks, critical_failures = _combined_check_evidence(
            check_evidence, case_asset_ids
        )
        owner = owners.get(use_case.use_case_owner_id)
        owner_name = (
            owner.display_name
            or " ".join(part for part in (owner.firstname, owner.lastname) if part)
            or owner.username
            if owner is not None
            else None
        )
        representative = (
            max(
                risks,
                key=lambda pair: (
                    pair[1].rag_status == "red",
                    pair[1].score is not None
                    and pair[1].score < (data.maximum_score or Decimal("0")),
                    -pair[1].score if pair[1].score is not None else Decimal("0"),
                ),
            )
            if risks
            else None
        )
        reason = (
            "Potential Data Quality risk is based on explicitly associated Data Products; actual Use Case impact has not been independently verified."
            if risks
            else "At least one explicitly associated Data Product has no active Data Quality Checks, so its quality is unassessed rather than confirmed poor."
        )
        if risks and unassessed_products:
            reason += " Other associated Products have no active checks and remain unassessed."
        findings.append(
            DataQualityInsightItem(
                entity_type="use_case",
                entity_id=use_case.id,
                name=use_case.name,
                url=mcp_service.marketplace_url("use_case", use_case.id),
                finding_type="potential_quality_risk"
                if risks
                else "unassessed_quality_coverage",
                severity="critical"
                if critical_failures
                else "high"
                if any(assessment.rag_status == "red" for _, assessment in risks)
                else "medium"
                if risks
                else "low",
                data_domain_id=use_case.domain_id,
                data_domain_name=domain_names.get(use_case.domain_id),
                owner_id=use_case.use_case_owner_id,
                owner_name=owner_name,
                quality_score=representative[1].score if representative else None,
                rag_status=representative[1].rag_status if representative else None,
                assessment_coverage=(
                    representative[1].coverage if representative else None
                ),
                assessed_at=representative[1].assessed_at if representative else None,
                reason=reason,
                recommendation=(
                    "Review the associated Product assessments and determine whether the affected quality conditions matter to this Use Case."
                    if risks
                    else "Establish active Data Quality Checks for the associated Product Assets before assessing quality risk."
                ),
                associated_products=[
                    _product_ref(product) for product, _assessment in risks
                ],
                unassessed_products=[
                    _product_ref(product) for product in unassessed_products
                ],
                relevant_assets=relevant_assets,
                relevant_checks=relevant_checks,
                critical_failures=critical_failures,
            )
        )
    findings.sort(
        key=lambda item: (
            _severity_rank(item.severity) * -1,
            item.name.casefold(),
            item.entity_id,
        )
    )
    return _finish(
        findings,
        evaluated=len(cases),
        limit=data.limit,
        offset=data.offset,
    )


def _matches_use_case_risk(
    assessment: DataQualityProductAssessment,
    data: UseCasesAtQualityRiskInput,
) -> bool:
    score = assessment.score
    return assessment.rag_status in data.rag_status and (
        assessment.rag_status == "red"
        or score is not None
        and (data.maximum_score is None or score < data.maximum_score)
    )
