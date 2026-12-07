"""SQL portfolio aggregation with one page of ORM metadata and no per-card reads."""

from datetime import UTC, datetime

from sqlalchemy import ColumnElement, String, case, func, or_, select, type_coerce
from sqlalchemy.orm import Session

from app.business_values.model import BusinessValue
from app.core.database.expressions import catalogue_text
from app.data_products.model import DataProduct, DataProductUseCase
from app.data_quality.scoring import MINIMUM_COVERAGE, product_quality_projection
from app.data_use_contracts.models import DataUseContract, DataUseContractDataProduct
from app.domains.model import Domain
from app.use_cases.model import UseCase, UseCaseActivity
from app.use_cases.overview_schemas import (
    AnnualValueSummary,
    BusinessValueSummary,
    ExposureProduct,
    OverviewFilters,
    PortfolioSummary,
    QualityExposure,
    UseCaseOverviewItem,
    UseCaseOverviewPage,
)
from app.use_cases.schemas import UseCaseResponse
from app.use_cases.strategy import strategy_filters, strategy_search
from app.users.model import User

FINANCIAL_UNITS = ("EUR", "USD", "GBP")
EXPOSURE_LABELS = {
    "at_risk": "DQ risk",
    "attention": "DQ attention",
    "healthy": "DQ healthy",
    "not_monitored": "Not monitored",
    "no_data_products": "No Data Products",
}


def eligible_annual_value():
    # Unit is free text, so accept only exact supported financial codes and explicitly yearly recurrence.
    unit = type_coerce(BusinessValue.unit, String())
    return (
        (BusinessValue.value_type == "QUANTITATIVE")
        & (BusinessValue.frequency == "RECURRING")
        & (BusinessValue.recurrence_period == "YEARLY")
        & unit.collate("C").in_(FINANCIAL_UNITS)
        & (func.char_length(unit) == 3)
    )


def overview_selection(
    filters: OverviewFilters,
    product_visibility: ColumnElement[bool] | None = None,
    now: datetime | None = None,
):
    # Product and benefit aggregations are independent, preventing their joins from multiplying either count.
    quality = product_quality_projection(now or datetime.now(UTC).replace(tzinfo=None))
    conditions = [product_visibility] if product_visibility is not None else []
    gap = (func.coalesce(quality.c.total_assets, 0) == 0) | (
        func.coalesce(quality.c.valid_assets, 0) < quality.c.total_assets
    )
    gap = gap | (quality.c.coverage < MINIMUM_COVERAGE)
    red, amber = quality.c.rag_status == "red", quality.c.rag_status == "amber"
    green = (quality.c.rag_status == "green") & ~gap
    product_counts = (
        select(
            DataProductUseCase.use_case_id.label("use_case_id"),
            func.count(func.distinct(DataProduct.id)).label("products"),
            func.sum(case((red, 1), else_=0)).label("red"),
            func.sum(case((amber, 1), else_=0)).label("amber"),
            func.sum(case((green, 1), else_=0)).label("green"),
            func.sum(case((gap, 1), else_=0)).label("gaps"),
        )
        .join(DataProduct, DataProduct.id == DataProductUseCase.data_product_id)
        .outerjoin(quality, quality.c.product_id == DataProduct.id)
        .where(*conditions)
        .group_by(DataProductUseCase.use_case_id)
        .subquery()
    )
    benefits = (
        select(
            BusinessValue.use_case_id.label("use_case_id"),
            func.count().label("benefits"),
            func.sum(
                case((BusinessValue.value_type == "QUANTITATIVE", 1), else_=0)
            ).label("quantitative"),
            func.sum(
                case(
                    (eligible_annual_value(), BusinessValue.estimated_value), else_=None
                )
            ).label("annual"),
            func.count(
                func.distinct(
                    case((eligible_annual_value(), BusinessValue.unit), else_=None)
                )
            ).label("currencies"),
        )
        .group_by(BusinessValue.use_case_id)
        .subquery()
    )
    products = func.coalesce(product_counts.c.products, 0)
    reds, ambers, greens = (
        func.coalesce(product_counts.c[key], 0) for key in ("red", "amber", "green")
    )
    unmonitored = products - reds - ambers - greens
    exposure = case(
        (products == 0, "no_data_products"),
        (reds > 0, "at_risk"),
        (ambers > 0, "attention"),
        (unmonitored > 0, "not_monitored"),
        else_="healthy",
    )
    value_type = case(
        (benefits.c.quantitative > 0, "quantitative"),
        (benefits.c.benefits > 0, "qualitative"),
        else_="unregistered",
    )
    predicates = strategy_filters(
        filters.strategic_importances, filters.strategic_drivers
    )
    if filters.domain_ids:
        predicates.append(UseCase.domain_id.in_(filters.domain_ids))
    if filters.statuses:
        predicates.append(UseCase.status.in_(filters.statuses))
    if filters.types:
        predicates.append(UseCase.type.in_(filters.types))
    if filters.quality_statuses:
        predicates.append(exposure.in_(filters.quality_statuses))
    if filters.business_values:
        predicates.append(value_type.in_(filters.business_values))
    term = filters.search.strip()
    if term:
        predicates.append(
            or_(
                strategy_search(term),
                *(
                    field.contains(term, autoescape=True)
                    for field in (
                        UseCase.name,
                        UseCase.description,
                        UseCase.business_objective,
                        Domain.name,
                        User.username,
                        catalogue_text(func.concat(User.firstname, " ", User.lastname)),
                    )
                ),
                select(BusinessValue.id)
                .where(
                    BusinessValue.use_case_id == UseCase.id,
                    or_(
                        BusinessValue.name.contains(term, autoescape=True),
                        BusinessValue.description.contains(term, autoescape=True),
                    ),
                )
                .exists(),
            )
        )
    # Keep selection scalar-only until paging; no assessment/owner relationship loads for portfolio rows.
    return (
        select(
            UseCase.id.label("id"),
            UseCase.name.label("name"),
            UseCase.updated_at.label("updated_at"),
            UseCase.strategic_importance.label("importance"),
            Domain.name.label("domain_name"),
            func.concat(User.firstname, " ", User.lastname).label("owner_name"),
            products.label("products"),
            reds.label("red"),
            ambers.label("amber"),
            greens.label("green"),
            unmonitored.label("unmonitored"),
            func.coalesce(product_counts.c.gaps, 0).label("gaps"),
            exposure.label("exposure"),
            benefits.c.annual.label("annual"),
            benefits.c.currencies.label("currencies"),
        )
        .join(Domain, Domain.id == UseCase.domain_id)
        .join(User, User.id == UseCase.use_case_owner_id)
        .outerjoin(product_counts, product_counts.c.use_case_id == UseCase.id)
        .outerjoin(benefits, benefits.c.use_case_id == UseCase.id)
        .where(*predicates)
    ).subquery()


def annual_summary(db: Session, selection) -> AnnualValueSummary:
    # Aggregate each eligible benefit exactly once across the fully filtered selection, never across currency groups.
    selected_ids = select(selection.c.id)
    groups = list(
        db.execute(
            select(
                BusinessValue.unit,
                func.sum(BusinessValue.estimated_value),
                func.count(),
            )
            .where(BusinessValue.use_case_id.in_(selected_ids), eligible_annual_value())
            .group_by(BusinessValue.unit)
        )
    )
    all_benefits = (
        db.scalar(
            select(func.count())
            .select_from(BusinessValue)
            .where(BusinessValue.use_case_id.in_(selected_ids))
        )
        or 0
    )
    eligible = sum(row[2] for row in groups)
    missing = (
        db.scalar(
            select(func.count())
            .select_from(selection)
            .where(selection.c.annual.is_(None))
        )
        or 0
    )
    complete = len(groups) == 1 and eligible == all_benefits and missing == 0
    return AnnualValueSummary(
        amount=groups[0][1] if len(groups) == 1 else None,
        currency=groups[0][0] if len(groups) == 1 else None,
        complete=complete,
        eligible_benefits=eligible,
        excluded_benefits=all_benefits - eligible,
        use_cases_without_eligible_value=missing,
        reason=None
        if complete
        else "Multiple currencies; no conversion is defined"
        if len(groups) > 1
        else "Only explicitly yearly EUR, USD or GBP benefits are eligible; other benefits and missing records are excluded",
    )


def overview(
    db: Session,
    filters: OverviewFilters,
    *,
    product_visibility: ColumnElement[bool] | None = None,
    include_contract_products: bool = True,
) -> UseCaseOverviewPage:
    # Every filter, KPI, sort and page derives from the identical authorized selection in this request.
    now = datetime.now(UTC).replace(tzinfo=None)
    selected = overview_selection(filters, product_visibility, now)
    summary_row = db.execute(
        select(
            func.count(),
            func.coalesce(
                func.sum(case((selected.c.importance == "critical", 1), else_=0)), 0
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            (selected.c.importance == "critical")
                            & (selected.c.exposure == "at_risk"),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
        ).select_from(selected)
    ).one()
    annual = annual_summary(db, selected)
    statement = select(selected)
    if filters.sort == "name-desc":
        order = [selected.c.name.desc()]
    elif filters.sort == "recent":
        order = [selected.c.updated_at.desc(), selected.c.name.asc()]
    elif filters.sort == "importance":
        order = [
            case(
                # Typed comparisons keep native PostgreSQL importance values compatible with bound labels.
                (selected.c.importance == "critical", 0),
                (selected.c.importance == "high", 1),
                (selected.c.importance == "medium", 2),
                (selected.c.importance == "low", 3),
                else_=4,
            ),
            selected.c.name.asc(),
        ]
    elif filters.sort == "quality":
        order = [
            case(
                {
                    "at_risk": 0,
                    "attention": 1,
                    "not_monitored": 2,
                    "healthy": 3,
                    "no_data_products": 4,
                },
                value=selected.c.exposure,
                else_=5,
            ),
            selected.c.name.asc(),
        ]
    elif filters.sort == "annual-value":
        # Currency conversion is unavailable; compare only single-currency EUR annual totals, with all others last.
        eur = select(BusinessValue.use_case_id).where(
            eligible_annual_value(), BusinessValue.unit == "EUR"
        )
        sortable = case(
            ((selected.c.currencies == 1) & selected.c.id.in_(eur), selected.c.annual),
            else_=None,
        )
        order = [sortable.is_(None), sortable.desc(), selected.c.name.asc()]
    else:
        order = [selected.c.name.asc()]
    rows = list(
        db.execute(
            statement.order_by(*order, selected.c.id.asc())
            .offset(filters.offset)
            .limit(filters.limit)
        ).mappings()
    )
    ids = [row["id"] for row in rows]
    # Match the detail's distinct contract Products, not the separate direct-link DQ dependencies.
    # All signed-in catalogue readers see governed usage; public reads must not reveal it.
    contract_counts: dict[int, int] = {}
    if ids and include_contract_products:
        contract_counts = {
            case_id: count
            for case_id, count in db.execute(
                select(
                    UseCaseActivity.use_case_id,
                    func.count(
                        func.distinct(DataUseContractDataProduct.data_product_id)
                    ),
                )
                .select_from(DataUseContract)
                .join(UseCaseActivity, DataUseContract.use_case_activity)
                .join(DataUseContractDataProduct, DataUseContract.data_products)
                .where(UseCaseActivity.use_case_id.in_(ids))
                .group_by(UseCaseActivity.use_case_id)
            )
        }
    cases = (
        {
            case.id: case
            for case in db.scalars(select(UseCase).where(UseCase.id.in_(ids)))
        }
        if ids
        else {}
    )
    benefits: dict[int, list[BusinessValue]] = {}
    if ids:
        for benefit in db.scalars(
            select(BusinessValue)
            .where(BusinessValue.use_case_id.in_(ids))
            .order_by(
                case((BusinessValue.value_type == "QUANTITATIVE", 0), else_=1),
                BusinessValue.id,
            )
        ):
            benefits.setdefault(benefit.use_case_id, []).append(benefit)
    # Fetch only the selected page's authorized dependency identities in one batched read.
    dependencies: dict[int, list[ExposureProduct]] = {}
    if ids:
        quality = product_quality_projection(now)
        dependency_rows = db.execute(
            select(
                DataProductUseCase.use_case_id,
                DataProduct.id,
                DataProduct.name,
                quality.c.rag_status,
                quality.c.total_assets,
                quality.c.valid_assets,
                quality.c.coverage,
            )
            .join(DataProduct, DataProduct.id == DataProductUseCase.data_product_id)
            .outerjoin(quality, quality.c.product_id == DataProduct.id)
            .where(
                DataProductUseCase.use_case_id.in_(ids),
                *([product_visibility] if product_visibility is not None else []),
            )
            .order_by(DataProduct.name, DataProduct.id)
        )
        for (
            case_id,
            product_id,
            name,
            rag,
            asset_count,
            valid_count,
            coverage,
        ) in dependency_rows:
            dependencies.setdefault(case_id, []).append(
                ExposureProduct(
                    id=product_id,
                    name=name,
                    rag_status=rag or "unknown",
                    monitoring_gap=not asset_count
                    or valid_count < asset_count
                    or coverage < MINIMUM_COVERAGE,
                )
            )
    items = []
    for row in rows:
        saved = benefits.get(row["id"], [])
        primary = saved[0] if saved else None
        value = BusinessValueSummary(
            type="quantitative"
            if primary and primary.value_type == "QUANTITATIVE"
            else "qualitative"
            if primary
            else "unregistered",
            benefit_id=primary.id if primary else None,
            name=primary.name if primary else None,
            amount=primary.estimated_value if primary else None,
            unit=primary.unit if primary else None,
            frequency=primary.frequency if primary else None,
            recurrence_period=primary.recurrence_period if primary else None,
            additional_benefits=max(0, len(saved) - 1),
        )
        exposure = QualityExposure(
            status=row["exposure"],
            label=EXPOSURE_LABELS[row["exposure"]],
            total_data_products=row["products"],
            red_products=row["red"],
            amber_products=row["amber"],
            green_products=row["green"],
            unmonitored_products=row["unmonitored"],
            monitoring_gap_products=row["gaps"],
        )
        items.append(
            UseCaseOverviewItem(
                **UseCaseResponse.model_validate(cases[row["id"]]).model_dump(),
                data_quality_products=dependencies.get(row["id"], []),
                domain_name=row["domain_name"],
                owner_name=row["owner_name"],
                business_value_summary=value,
                linked_data_product_count=contract_counts.get(row["id"], 0),
                data_quality_exposure=exposure,
            )
        )
    return UseCaseOverviewPage(
        items=items,
        total=summary_row[0],
        summary=PortfolioSummary(
            total_use_cases=summary_row[0],
            critical_use_cases=int(summary_row[1]),
            expected_annual_value=annual,
            critical_with_dq_risks=int(summary_row[2]),
        ),
        offset=filters.offset,
        limit=filters.limit,
    )
