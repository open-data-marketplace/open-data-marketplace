"""Domain-card adapters over the shared versioned metric measurements."""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.data_management_maturity.metric_catalogue import MetricId
from app.data_management_maturity.metric_measurement import (
    domain_records,
    measure_domain,
)
from app.users.model import User

DomainMaturityKey = Literal["product_reuse", "cde_coverage", "missing_business_value"]
METRIC_IDS: dict[DomainMaturityKey, MetricId] = {
    "product_reuse": "data_product.registered_reuse_pct",
    "cde_coverage": "cde.configured_quality_coverage_pct",
    "missing_business_value": "use_case.missing_recorded_business_value_pct",
}


class DomainMaturityMetric(BaseModel):
    key: DomainMaturityKey
    numerator: int
    denominator: int
    percentage: Decimal | None


class DomainMaturitySummary(BaseModel):
    items: list[DomainMaturityMetric]


class DomainMaturityRecord(BaseModel):
    id: int
    name: str
    href: str


class DomainMaturityRecords(BaseModel):
    items: list[DomainMaturityRecord]
    total: int
    offset: int
    limit: int


def summary(db: Session, actor: User, domain_id: int) -> DomainMaturitySummary:
    """Use the shared predicates for all three visible Domain indicators."""
    items = []
    for key, metric_id in METRIC_IDS.items():
        result = measure_domain(db, actor, metric_id, domain_id)
        items.append(
            DomainMaturityMetric(
                key=key,
                numerator=result.numerator,
                denominator=result.denominator,
                percentage=result.percentage,
            )
        )
    return DomainMaturitySummary(items=items)


def records(
    db: Session,
    actor: User,
    domain_id: int,
    key: DomainMaturityKey,
    offset: int,
    limit: int,
) -> DomainMaturityRecords:
    """Page numerator identities from the same predicate as the summary."""
    metric_id = METRIC_IDS[key]
    total, rows = domain_records(db, actor, metric_id, domain_id, offset, limit)
    prefix = {
        "product_reuse": "products/",
        "cde_coverage": "critical-data-elements/",
        "missing_business_value": "use-cases/",
    }[key]
    return DomainMaturityRecords(
        items=[
            DomainMaturityRecord(
                id=identifier, name=name, href=f"#{prefix}{identifier}"
            )
            for identifier, name in rows
        ],
        total=total,
        offset=offset,
        limit=limit,
    )
