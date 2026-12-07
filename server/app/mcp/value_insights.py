"""Read-only findings on Data Product consumption and Use Case Business Value for MCP."""

from collections import defaultdict
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Select, case, distinct, func, literal, select, union
from sqlalchemy.orm import Session

from app.authorization.principal import AgentPrincipal, Principal
from app.business_values.model import BusinessValue
from app.data_management_maturity import service as maturity_service
from app.data_management_maturity.queries import (
    contract_qualifies,
    meaningful_business_value_checks,
)
from app.data_products.model import DataProduct, DataProductUseCase
from app.data_use_contracts.models import DataUseContract, DataUseContractDataProduct
from app.domains.model import Domain
from app.mcp import service as mcp_service
from app.mcp.config import settings
from app.use_cases.model import UseCase

MAX_PAGE_SIZE = 50
MAX_EVIDENCE_PER_ITEM = 10

ConsumptionFinding = Literal["no_consumption_evidence", "limited_consumption_evidence"]
ConsumptionSource = Literal["discovery_link", "approved_contract"]
BusinessValueFinding = Literal[
    "no_business_value_evidence",
    "incomplete_business_value_evidence",
    "below_minimum_meaningful_business_values",
]
BusinessValueCheck = Literal[
    "invalid_measurement",
    "invalid_recurrence",
    "no_informative_name_or_description",
]


class _PagedInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    data_domain_id: int | None = Field(default=None, gt=0, le=2**31 - 1)
    domain_ids: list[Annotated[int, Field(gt=0, le=2**31 - 1)]] | None = Field(
        default=None, max_length=1000
    )
    limit: int = Field(default=25, ge=1, le=MAX_PAGE_SIZE)
    offset: int = Field(default=0, ge=0, le=10000)


class FindUnusedDataProductsInput(_PagedInput):
    # Defaults to the configured threshold so one policy applies unless a caller narrows it.
    minimum_consuming_use_cases: int | None = Field(default=None, ge=1, le=1000)


class FindUseCasesWithoutBusinessValueInput(_PagedInput):
    minimum_meaningful_business_values: int | None = Field(default=None, ge=1, le=100)


class ConsumingUseCase(BaseModel):
    use_case_id: int
    use_case_name: str
    use_case_url: str
    evidence_sources: list[ConsumptionSource]


class UnusedDataProductItem(BaseModel):
    data_product_id: int
    data_product_name: str
    data_product_url: str
    data_product_status: str
    data_domain_id: int
    data_domain_name: str
    finding_type: ConsumptionFinding
    consuming_use_case_count: int
    linked_active_use_case_count: int
    approved_contract_count: int
    implemented_contract_count: int
    consuming_use_cases: list[ConsumingUseCase]
    consuming_use_cases_truncated: bool
    reason: str
    recommendation: str


class ConsumptionMetadata(BaseModel):
    threshold_used: int
    filters_applied: dict[str, int | list[int] | None]
    effective_contract_date: date
    deduplication_basis: str
    total: int
    limit: int
    offset: int
    returned: int
    has_more: bool
    evidence_limit_per_item: int = MAX_EVIDENCE_PER_ITEM
    generated_at: datetime


class FindUnusedDataProductsResponse(BaseModel):
    items: list[UnusedDataProductItem]
    metadata: ConsumptionMetadata
    limitations: list[str]


class BusinessValueEvidence(BaseModel):
    business_value_id: int
    name: str
    value_type: str
    category: str
    estimated_value: Decimal | None
    unit: str | None
    frequency: str
    recurrence_period: str | None
    impact: str
    source: str
    meaningful: bool
    failed_checks: list[BusinessValueCheck]


class UseCaseValueItem(BaseModel):
    use_case_id: int
    use_case_name: str
    use_case_url: str
    use_case_status: str
    data_domain_id: int
    data_domain_name: str
    use_case_owner_id: int
    finding_type: BusinessValueFinding
    business_value_count: int
    meaningful_business_value_count: int
    required_meaningful_business_values: int
    evidence: list[BusinessValueEvidence]
    evidence_truncated: bool
    reason: str
    recommendation: str


class BusinessValueMetadata(BaseModel):
    threshold_used: int
    filters_applied: dict[str, int | list[int] | None]
    statuses_evaluated: list[str]
    total: int
    limit: int
    offset: int
    returned: int
    has_more: bool
    evidence_limit_per_item: int = MAX_EVIDENCE_PER_ITEM
    generated_at: datetime


class FindUseCasesWithoutBusinessValueResponse(BaseModel):
    items: list[UseCaseValueItem]
    metadata: BusinessValueMetadata
    limitations: list[str]


def _authorize(actor: Principal) -> None:
    """Keep these enterprise findings behind the existing maturity-read capability."""
    maturity_service.authorize_evaluation(actor)
    if (
        isinstance(actor, AgentPrincipal)
        and "data_management_maturity:enterprise_read" not in actor.permissions
    ):
        raise HTTPException(
            403, "An explicit enterprise Data Management insight grant is required"
        )


def _require_domain(db: Session, domain_id: int | None) -> None:
    """Reject a Data Domain filter that does not exist instead of returning an empty page."""
    if domain_id is not None and db.get(Domain, domain_id) is None:
        raise HTTPException(404, "Data Domain not found")


def _consumption_evidence(effective_date: date) -> tuple[Select, Select]:
    """Build the two evidence streams: active discovery links and currently approved contracts."""
    links = (
        select(
            DataProductUseCase.data_product_id.label("data_product_id"),
            DataProductUseCase.use_case_id.label("use_case_id"),
            literal("discovery_link").label("source"),
        )
        .join(UseCase, UseCase.id == DataProductUseCase.use_case_id)
        .where(UseCase.status == "active")
    )
    # Reuse the maturity contract rules so "approved" means the same as in the KPIs.
    contracts = (
        select(
            DataUseContractDataProduct.data_product_id.label("data_product_id"),
            DataUseContract.use_case_id.label("use_case_id"),
            literal("approved_contract").label("source"),
        )
        .select_from(DataUseContractDataProduct)
        .join(
            DataUseContract,
            DataUseContract.id == DataUseContractDataProduct.data_use_contract_id,
        )
        .join(UseCase, UseCase.id == DataUseContract.use_case_id)
        .where(contract_qualifies(effective_date))
    )
    return links, contracts


def find_unused_data_products(
    db: Session, actor: Principal, data: FindUnusedDataProductsInput
) -> FindUnusedDataProductsResponse:
    """Find published Data Products whose recorded consumption is absent or below the threshold."""
    _authorize(actor)
    _require_domain(db, data.data_domain_id)
    threshold = data.minimum_consuming_use_cases or settings.minimum_consuming_use_cases
    effective_date = datetime.now(UTC).date()
    links, contracts = _consumption_evidence(effective_date)

    # Each evidence type is aggregated separately so joins cannot multiply counts.
    consumers = union(
        links.with_only_columns(
            DataProductUseCase.data_product_id.label("data_product_id"),
            DataProductUseCase.use_case_id.label("use_case_id"),
        ),
        contracts.with_only_columns(
            DataUseContractDataProduct.data_product_id.label("data_product_id"),
            DataUseContract.use_case_id.label("use_case_id"),
        ),
    ).subquery("consumers")
    consumer_counts = (
        select(
            consumers.c.data_product_id,
            func.count(distinct(consumers.c.use_case_id)).label("consumers"),
        )
        .group_by(consumers.c.data_product_id)
        .subquery("consumer_counts")
    )
    link_counts = (
        links.with_only_columns(
            DataProductUseCase.data_product_id.label("data_product_id"),
            func.count(distinct(DataProductUseCase.use_case_id)).label("links"),
        )
        .group_by(DataProductUseCase.data_product_id)
        .subquery("link_counts")
    )
    contract_counts = (
        contracts.with_only_columns(
            DataUseContractDataProduct.data_product_id.label("data_product_id"),
            func.count(distinct(DataUseContract.id)).label("approved"),
            func.count(
                distinct(
                    case((DataUseContract.status == "implemented", DataUseContract.id))
                )
            ).label("implemented"),
        )
        .group_by(DataUseContractDataProduct.data_product_id)
        .subquery("contract_counts")
    )
    consumer_total = func.coalesce(consumer_counts.c.consumers, 0)
    # Only published products are expected to be consumed; other lifecycle stages never match.
    base = (
        select(
            DataProduct.id,
            DataProduct.name,
            DataProduct.status,
            DataProduct.domain_id,
            Domain.name.label("domain_name"),
            consumer_total.label("consumers"),
            func.coalesce(link_counts.c.links, 0).label("links"),
            func.coalesce(contract_counts.c.approved, 0).label("approved"),
            func.coalesce(contract_counts.c.implemented, 0).label("implemented"),
        )
        .join(Domain, Domain.id == DataProduct.domain_id)
        .outerjoin(consumer_counts, consumer_counts.c.data_product_id == DataProduct.id)
        .outerjoin(link_counts, link_counts.c.data_product_id == DataProduct.id)
        .outerjoin(contract_counts, contract_counts.c.data_product_id == DataProduct.id)
        .where(DataProduct.status == "published", consumer_total < threshold)
    )
    if data.data_domain_id is not None:
        base = base.where(DataProduct.domain_id == data.data_domain_id)
    if data.domain_ids is not None:
        base = base.where(DataProduct.domain_id.in_(data.domain_ids))
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.execute(
        base.order_by(consumer_total, DataProduct.name, DataProduct.id)
        .limit(data.limit)
        .offset(data.offset)
    ).all()

    # One batch lookup names the consuming Use Cases of the returned page.
    evidence: dict[int, dict[int, set[ConsumptionSource]]] = defaultdict(
        lambda: defaultdict(set)
    )
    names: dict[int, str] = {}
    page_ids = [row.id for row in rows]
    if page_ids:
        for stream in _consumption_evidence(effective_date):
            for product_id, use_case_id, name, source in db.execute(
                stream.with_only_columns(
                    stream.selected_columns.data_product_id,
                    stream.selected_columns.use_case_id,
                    UseCase.name,
                    stream.selected_columns.source,
                ).where(stream.selected_columns.data_product_id.in_(page_ids))
            ):
                evidence[product_id][use_case_id].add(source)
                names[use_case_id] = name

    items: list[UnusedDataProductItem] = []
    for row in rows:
        consuming = sorted(evidence[row.id])
        finding: ConsumptionFinding = (
            "no_consumption_evidence"
            if row.consumers == 0
            else "limited_consumption_evidence"
        )
        items.append(
            UnusedDataProductItem(
                data_product_id=row.id,
                data_product_name=row.name,
                data_product_url=mcp_service.marketplace_url("data_product", row.id),
                data_product_status=row.status,
                data_domain_id=row.domain_id,
                data_domain_name=row.domain_name,
                finding_type=finding,
                consuming_use_case_count=row.consumers,
                linked_active_use_case_count=row.links,
                approved_contract_count=row.approved,
                implemented_contract_count=row.implemented,
                consuming_use_cases=[
                    ConsumingUseCase(
                        use_case_id=use_case_id,
                        use_case_name=names[use_case_id],
                        use_case_url=mcp_service.marketplace_url(
                            "use_case", use_case_id
                        ),
                        evidence_sources=sorted(evidence[row.id][use_case_id]),
                    )
                    for use_case_id in consuming[:MAX_EVIDENCE_PER_ITEM]
                ],
                consuming_use_cases_truncated=len(consuming) > MAX_EVIDENCE_PER_ITEM,
                reason=(
                    "No active Use Case is linked to this published Data Product and no "
                    "current approved contract covers it."
                    if finding == "no_consumption_evidence"
                    else f"Only {row.consumers} distinct active Use Case(s) consume this "
                    f"published Data Product; the minimum is {threshold}."
                ),
                recommendation=(
                    "Confirm whether the Data Product is still needed, promote it to "
                    "potential consumers, or retire it."
                ),
            )
        )
    return FindUnusedDataProductsResponse(
        items=items,
        metadata=ConsumptionMetadata(
            threshold_used=threshold,
            filters_applied={
                "data_domain_id": data.data_domain_id,
                **(
                    {"domain_ids": data.domain_ids}
                    if data.domain_ids is not None
                    else {}
                ),
            },
            effective_contract_date=effective_date,
            deduplication_basis=(
                "Consuming Use Cases are distinct active Use Cases with a discovery link "
                "or a current approved contract; a Use Case with both counts once."
            ),
            total=total,
            limit=data.limit,
            offset=data.offset,
            returned=len(items),
            has_more=data.offset + data.limit < total,
            generated_at=datetime.now(UTC),
        ),
        limitations=[
            "Only Data Products with published status are evaluated.",
            "Evidence reflects registered relationships, not observed runtime usage.",
            "Approved contracts follow the maturity rules: approved Product approval, approved or implemented contract, current dates and an active Use Case.",
            "Implemented contracts are the only access relationship in the model; they are a subset of approved contracts and add no separate consumer.",
            "Proposed, rejected, pending, expired and retired-Use-Case relationships are not counted as consumption.",
        ],
    )


def find_use_cases_without_meaningful_business_value(
    db: Session, actor: Principal, data: FindUseCasesWithoutBusinessValueInput
) -> FindUseCasesWithoutBusinessValueResponse:
    """Find active Use Cases lacking enough registered, complete Business Value evidence."""
    _authorize(actor)
    _require_domain(db, data.data_domain_id)
    threshold = (
        data.minimum_meaningful_business_values
        or settings.minimum_meaningful_business_values
    )
    checks = meaningful_business_value_checks()
    # Reuse the maturity completeness policy so both surfaces always agree.
    meaningful = checks["structurally_complete"] & (
        checks["informative_name"] | checks["informative_description"]
    )
    value_counts = (
        select(
            BusinessValue.use_case_id.label("use_case_id"),
            func.count(BusinessValue.id).label("total"),
            func.sum(case((meaningful, 1), else_=0)).label("meaningful"),
        )
        .group_by(BusinessValue.use_case_id)
        .subquery("value_counts")
    )
    meaningful_total = func.coalesce(value_counts.c.meaningful, 0)
    base = (
        select(
            UseCase.id,
            UseCase.name,
            UseCase.status,
            UseCase.domain_id,
            UseCase.use_case_owner_id,
            Domain.name.label("domain_name"),
            func.coalesce(value_counts.c.total, 0).label("total"),
            meaningful_total.label("meaningful"),
        )
        .join(Domain, Domain.id == UseCase.domain_id)
        .outerjoin(value_counts, value_counts.c.use_case_id == UseCase.id)
        .where(UseCase.status == "active", meaningful_total < threshold)
    )
    if data.data_domain_id is not None:
        base = base.where(UseCase.domain_id == data.data_domain_id)
    if data.domain_ids is not None:
        base = base.where(UseCase.domain_id.in_(data.domain_ids))
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.execute(
        base.order_by(UseCase.name, UseCase.id).limit(data.limit).offset(data.offset)
    ).all()

    # One batch lookup explains each returned Use Case's registered values.
    values_by_use_case: dict[int, list[BusinessValueEvidence]] = defaultdict(list)
    page_ids = [row.id for row in rows]
    if page_ids:
        for value, is_meaningful, shape, recurrence, informative in db.execute(
            select(
                BusinessValue,
                meaningful.label("meaningful"),
                checks["measurement_shape_valid"].label("shape"),
                checks["recurrence_valid"].label("recurrence"),
                (checks["informative_name"] | checks["informative_description"]).label(
                    "informative"
                ),
            )
            .where(BusinessValue.use_case_id.in_(page_ids))
            .order_by(BusinessValue.use_case_id, BusinessValue.id)
        ):
            failed: list[BusinessValueCheck] = []
            if not shape:
                failed.append("invalid_measurement")
            if not recurrence:
                failed.append("invalid_recurrence")
            if not informative:
                failed.append("no_informative_name_or_description")
            values_by_use_case[value.use_case_id].append(
                BusinessValueEvidence(
                    business_value_id=value.id,
                    name=value.name,
                    value_type=str(value.value_type),
                    category=str(value.category),
                    estimated_value=value.estimated_value,
                    unit=value.unit,
                    frequency=str(value.frequency),
                    recurrence_period=(
                        str(value.recurrence_period)
                        if value.recurrence_period is not None
                        else None
                    ),
                    impact=str(value.impact),
                    source=str(value.source),
                    meaningful=bool(is_meaningful),
                    failed_checks=failed,
                )
            )

    items: list[UseCaseValueItem] = []
    for row in rows:
        values = values_by_use_case[row.id]
        finding: BusinessValueFinding
        if row.total == 0:
            finding = "no_business_value_evidence"
            reason = "No Business Value is registered for this active Use Case."
            recommendation = "Register at least one complete Business Value."
        elif row.meaningful == 0:
            finding = "incomplete_business_value_evidence"
            reason = (
                "Business Values are registered but none meets the completeness policy."
            )
            recommendation = (
                "Complete the failed checks on at least one Business Value."
            )
        else:
            finding = "below_minimum_meaningful_business_values"
            reason = (
                f"{row.meaningful} meaningful Business Value(s) are registered; "
                f"the minimum is {threshold}."
            )
            recommendation = "Register or complete further Business Values."
        # Failing values come first because they are what the owner must fix.
        ordered = sorted(values, key=lambda value: value.meaningful)
        items.append(
            UseCaseValueItem(
                use_case_id=row.id,
                use_case_name=row.name,
                use_case_url=mcp_service.marketplace_url("use_case", row.id),
                use_case_status=row.status,
                data_domain_id=row.domain_id,
                data_domain_name=row.domain_name,
                use_case_owner_id=row.use_case_owner_id,
                finding_type=finding,
                business_value_count=row.total,
                meaningful_business_value_count=row.meaningful,
                required_meaningful_business_values=threshold,
                evidence=ordered[:MAX_EVIDENCE_PER_ITEM],
                evidence_truncated=len(ordered) > MAX_EVIDENCE_PER_ITEM,
                reason=reason,
                recommendation=recommendation,
            )
        )
    return FindUseCasesWithoutBusinessValueResponse(
        items=items,
        metadata=BusinessValueMetadata(
            threshold_used=threshold,
            filters_applied={
                "data_domain_id": data.data_domain_id,
                **(
                    {"domain_ids": data.domain_ids}
                    if data.domain_ids is not None
                    else {}
                ),
            },
            statuses_evaluated=["active"],
            total=total,
            limit=data.limit,
            offset=data.offset,
            returned=len(items),
            has_more=data.offset + data.limit < total,
            generated_at=datetime.now(UTC),
        ),
        limitations=[
            "Only Use Cases with active status are evaluated; proposed and retired Use Cases are excluded.",
            "A Business Value is meaningful when it is structurally complete (valid measurement and recurrence) and has an informative name or description.",
            "This checks deterministic completeness of recorded metadata, not verified financial outcomes.",
            "The Use Case business objective field is not evaluated by this check.",
            "Evidence is capped at 10 Business Values per Use Case; counts cover all registered values.",
        ],
    )
