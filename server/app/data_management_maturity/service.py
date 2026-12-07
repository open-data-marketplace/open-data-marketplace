"""Authorization, scope resolution, aggregation, and drill-down coordination."""

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.authorization import policy
from app.authorization.principal import Principal
from app.data_management_maturity.definitions import (
    DEFINITIONS,
    DEFINITIONS_BY_KEY,
    KPI_KEYS,
    KPIDefinition,
    KpiKey,
)
from app.data_management_maturity.queries import (
    BUCKET_DOMAIN,
    BUCKET_SHARED,
    BUCKET_UNASSIGNED,
    QueryScope,
    apply_scope,
    asset_population,
    cde_query,
    grouped_counts,
    products_query,
    record_population,
    use_case_query,
)
from app.data_management_maturity.schemas import (
    Attribution,
    AttributionScope,
    DomainMetricRow,
    DrilldownPage,
    EntityRecord,
    EvaluationMetadata,
    Metric,
    Overview,
    ResolvedFilters,
)
from app.domains.model import Domain
from app.users.model import User

logger = logging.getLogger(__name__)
_SNAPSHOT_SESSION_KEY = "data_management_maturity_repeatable_read"
_ONE_DECIMAL = Decimal("0.1")


@dataclass(frozen=True)
class DomainInfo:
    """Publicly returned, directly attributed Data Domain metadata."""

    id: int
    name: str
    parent_id: int | None
    parent_name: str | None


@dataclass(frozen=True)
class ResolvedScope:
    """Validated request scope and its disjoint domain/bucket query selection."""

    requested_domain_ids: tuple[int, ...]
    domain_scope: Literal["direct", "descendants"]
    domain_ids: tuple[int, ...]
    include_enterprise_shared: bool
    include_unassigned: bool

    def query_scope(self) -> QueryScope:
        return QueryScope(
            domain_ids=self.domain_ids,
            include_enterprise_shared=self.include_enterprise_shared,
            include_unassigned=self.include_unassigned,
        )


MetricCounts = dict[KpiKey, dict[tuple[str, int | None], list[int]]]


def authorize_evaluation(actor: Principal) -> None:
    """Keep enterprise maturity access explicit at every service entry point."""
    if isinstance(actor, User) and actor.is_disabled:
        raise HTTPException(status_code=401, detail="Not authenticated")
    if not policy.can_read_data_management_maturity(actor):
        raise HTTPException(
            status_code=403,
            detail="Data Management Maturity read permission is required",
        )


def establish_snapshot(db: Session) -> None:
    """Pin measurement reads to one PostgreSQL repeatable-read transaction snapshot."""
    if db.info.get(_SNAPSHOT_SESSION_KEY):
        return
    if not db.in_transaction():
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
        db.info[_SNAPSHOT_SESSION_KEY] = True
        return
    isolation = db.scalar(text("SHOW transaction_isolation"))
    if not isinstance(isolation, str) or isolation.upper() != "REPEATABLE READ":
        raise HTTPException(
            status_code=503,
            detail="A consistent measurement snapshot is unavailable",
        )
    db.info[_SNAPSHOT_SESSION_KEY] = True


def _resolve_scope(
    db: Session,
    domain_ids: list[int] | None,
    domain_scope: Literal["direct", "descendants"],
    include_enterprise_shared: bool | None,
    include_unassigned: bool | None,
) -> tuple[ResolvedScope, dict[int, DomainInfo]]:
    """Expand selected Domain roots without rolling child counts into parent rows."""
    requested = tuple(dict.fromkeys(domain_ids or ()))
    if domain_ids is not None and not requested:
        raise HTTPException(422, "At least one positive domain_id is required")
    if any(identity < 1 or identity > 2_147_483_647 for identity in requested):
        raise HTTPException(422, "domain_ids must contain positive 32-bit identifiers")
    if domain_scope == "descendants" and not requested:
        raise HTTPException(
            422, "domain_scope=descendants requires at least one domain_id"
        )

    rows = db.execute(select(Domain.id, Domain.name, Domain.parent_domain_id)).all()
    parent_ids = {row.id: row.parent_domain_id for row in rows}
    names = {row.id: row.name for row in rows}
    by_id = {
        row.id: DomainInfo(
            id=row.id,
            name=row.name,
            parent_id=row.parent_domain_id,
            parent_name=names.get(row.parent_domain_id),
        )
        for row in rows
    }

    if requested and set(requested) - by_id.keys():
        raise HTTPException(404, "One or more requested Data Domains were not found")

    if requested:
        resolved = set(requested)
        if domain_scope == "descendants":
            changed = True
            while changed:
                children = {
                    identity
                    for identity, parent_id in parent_ids.items()
                    if parent_id in resolved and identity not in resolved
                }
                changed = bool(children)
                resolved.update(children)
        include_shared = bool(include_enterprise_shared)
        include_unassigned_value = bool(include_unassigned)
    else:
        resolved = set(by_id)
        include_shared = (
            True if include_enterprise_shared is None else include_enterprise_shared
        )
        include_unassigned_value = (
            True if include_unassigned is None else include_unassigned
        )

    return (
        ResolvedScope(
            requested_domain_ids=requested,
            domain_scope=domain_scope,
            domain_ids=tuple(sorted(resolved)),
            include_enterprise_shared=include_shared,
            include_unassigned=include_unassigned_value,
        ),
        by_id,
    )


def _attribution(
    bucket: str, domain_id: int | None, domains: dict[int, DomainInfo]
) -> Attribution:
    """Describe direct Data Domain attribution or one explicit non-domain bucket."""
    if bucket == BUCKET_SHARED:
        return Attribution(kind=BUCKET_SHARED)
    if bucket == BUCKET_UNASSIGNED:
        return Attribution(kind=BUCKET_UNASSIGNED)
    domain = domains.get(domain_id) if domain_id is not None else None
    if domain is None:
        raise HTTPException(
            status_code=503, detail="A measurement has invalid Data Domain attribution"
        )
    return Attribution(
        kind=BUCKET_DOMAIN,
        domain_id=domain.id,
        domain_name=domain.name,
        parent_domain_id=domain.parent_id,
        parent_domain_name=domain.parent_name,
    )


def _percentage(
    numerator: int, denominator: int
) -> tuple[float | None, Literal["available", "not_applicable"]]:
    """Apply the shared one-decimal, half-up percentage policy."""
    if denominator == 0:
        return None, "not_applicable"
    value = (Decimal(100) * Decimal(numerator) / Decimal(denominator)).quantize(
        _ONE_DECIMAL, rounding=ROUND_HALF_UP
    )
    return float(value), "available"


def _metric(key: KpiKey, numerator: int, denominator: int) -> Metric:
    percentage, percentage_status = _percentage(numerator, denominator)
    return Metric(
        kpi_key=key,
        definition_version=DEFINITIONS_BY_KEY[key].definition_version,
        numerator=numerator,
        denominator=denominator,
        percentage=percentage,
        percentage_status=percentage_status,
    )


def _add_counts(
    counts: MetricCounts,
    key: KpiKey,
    row,
    is_numerator: bool,
) -> None:
    """Accumulate each grouped population into its direct bucket only."""
    identity = (row.bucket, row.domain_id)
    values = counts[key].setdefault(identity, [0, 0])
    values[1] += int(row.row_count)
    if is_numerator:
        values[0] += int(row.row_count)


def _empty_counts(selected: tuple[KpiKey, ...]) -> MetricCounts:
    return {key: {} for key in selected}


def _evaluation(started: datetime, effective_date: date) -> EvaluationMetadata:
    return EvaluationMetadata(
        evaluation_started_at=started,
        evaluation_completed_at=datetime.now(UTC),
        effective_contract_date=effective_date,
    )


def _metric_map_for_scope(
    counts: MetricCounts,
    selected: tuple[KpiKey, ...],
    identities: list[tuple[str, int | None]],
) -> tuple[list[Metric], dict[KpiKey, tuple[int, int]]]:
    """Build metrics from counts in the requested disjoint rows, never averages."""
    totals: dict[KpiKey, tuple[int, int]] = {}
    metrics: list[Metric] = []
    for key in selected:
        numerator = sum(counts[key].get(identity, [0, 0])[0] for identity in identities)
        denominator = sum(
            counts[key].get(identity, [0, 0])[1] for identity in identities
        )
        totals[key] = (numerator, denominator)
        metrics.append(_metric(key, numerator, denominator))
    return metrics, totals


def _selected_keys(kpi_keys: list[str] | None) -> tuple[KpiKey, ...]:
    """Reject an empty or unknown KPI selection before running measurement queries."""
    if kpi_keys is None:
        return KPI_KEYS
    if not kpi_keys:
        raise HTTPException(422, "Select at least one kpi_key")
    selected: list[KpiKey] = []
    for key in dict.fromkeys(kpi_keys):
        definition = DEFINITIONS_BY_KEY.get(key)
        if definition is None:
            raise HTTPException(422, "One or more selected KPI keys are unsupported")
        selected.append(definition.key)
    return tuple(selected)


def _read_aggregates(
    db: Session,
    scope: ResolvedScope,
    selected: tuple[KpiKey, ...],
    effective_date: date,
) -> MetricCounts:
    """Run one aggregate per entity family, sharing Product and Asset evaluators."""
    query_scope = scope.query_scope()
    counts = _empty_counts(selected)

    if "use_cases_without_meaningful_business_value" in selected:
        groups = grouped_counts(db, use_case_query(), query_scope, ("numerator",))
        for row in groups:
            _add_counts(
                counts,
                "use_cases_without_meaningful_business_value",
                row,
                bool(row.numerator),
            )

    product_keys = {
        "data_products_without_consuming_use_cases",
        "data_products_without_business_terms",
    }
    if product_keys.intersection(selected):
        groups = grouped_counts(
            db,
            products_query(effective_date),
            query_scope,
            ("no_consumers", "no_terms"),
        )
        for row in groups:
            if "data_products_without_consuming_use_cases" in selected:
                _add_counts(
                    counts,
                    "data_products_without_consuming_use_cases",
                    row,
                    bool(row.no_consumers),
                )
            if "data_products_without_business_terms" in selected:
                _add_counts(
                    counts,
                    "data_products_without_business_terms",
                    row,
                    bool(row.no_terms),
                )

    asset_keys = {
        "data_assets_without_description",
        "data_assets_without_effective_data_owner",
    }
    if asset_keys.intersection(selected):
        with_ownership = "data_assets_without_effective_data_owner" in selected
        assets = asset_population(include_ownership=with_ownership, scope=query_scope)
        group_columns = (
            ("blank_description", "no_effective_owner", "owner_integrity_error")
            if with_ownership
            else ("blank_description",)
        )
        try:
            groups = grouped_counts(db, assets, query_scope, group_columns)
        except DBAPIError:
            if with_ownership:
                logger.exception(
                    "Data Management Maturity ownership evaluation failed during recursive Asset traversal"
                )
                raise HTTPException(
                    status_code=503,
                    detail="Data Owner completeness could not be evaluated safely",
                ) from None
            raise
        if with_ownership and any(bool(row.owner_integrity_error) for row in groups):
            logger.error(
                "Data Management Maturity found an invalid nearest Asset owner assignment"
            )
            raise HTTPException(
                status_code=503,
                detail="Data Owner completeness could not be evaluated safely",
            )
        for row in groups:
            if "data_assets_without_description" in selected:
                _add_counts(
                    counts,
                    "data_assets_without_description",
                    row,
                    bool(row.blank_description),
                )
            if "data_assets_without_effective_data_owner" in selected:
                _add_counts(
                    counts,
                    "data_assets_without_effective_data_owner",
                    row,
                    bool(row.no_effective_owner),
                )

    if "approved_cdes" in selected:
        groups = grouped_counts(db, cde_query(), query_scope, ("numerator",))
        for row in groups:
            _add_counts(counts, "approved_cdes", row, bool(row.numerator))

    return counts


def get_overview(
    db: Session,
    actor: Principal,
    *,
    domain_ids: list[int] | None = None,
    domain_scope: Literal["direct", "descendants"] = "direct",
    kpi_keys: list[str] | None = None,
    include_enterprise_shared: bool | None = None,
    include_unassigned: bool | None = None,
    _evaluation_started_at: datetime | None = None,
) -> Overview:
    """Evaluate selected live KPIs for one authorized, repeatable-read scope."""
    authorize_evaluation(actor)
    selected = _selected_keys(kpi_keys)
    establish_snapshot(db)
    started = _evaluation_started_at or datetime.now(UTC)
    effective_date = started.date()
    scope, domains = _resolve_scope(
        db,
        domain_ids,
        domain_scope,
        include_enterprise_shared,
        include_unassigned,
    )
    counts = _read_aggregates(db, scope, selected, effective_date)

    row_identities: list[tuple[str, int | None]] = [
        (BUCKET_DOMAIN, identity) for identity in scope.domain_ids
    ]
    if scope.include_enterprise_shared:
        row_identities.append((BUCKET_SHARED, None))
    if scope.include_unassigned:
        row_identities.append((BUCKET_UNASSIGNED, None))
    metric_rows: list[DomainMetricRow] = []
    for bucket, identity in row_identities:
        metric_list, _ = _metric_map_for_scope(counts, selected, [(bucket, identity)])
        metric_rows.append(
            DomainMetricRow(
                attribution=_attribution(bucket, identity, domains),
                metrics=metric_list,
            )
        )
    summary, _ = _metric_map_for_scope(counts, selected, row_identities)
    return Overview(
        definitions=[DEFINITIONS_BY_KEY[key] for key in selected],
        summary=summary,
        rows=metric_rows,
        filters=ResolvedFilters(
            requested_domain_ids=list(scope.requested_domain_ids),
            domain_scope=scope.domain_scope,
            resolved_domain_ids=list(scope.domain_ids),
            include_enterprise_shared=scope.include_enterprise_shared,
            include_unassigned=scope.include_unassigned,
            kpi_keys=list(selected),
        ),
        evaluation=_evaluation(started, effective_date),
    )


def list_definitions(actor: Principal) -> list[KPIDefinition]:
    """Return the same policy registry embedded in the overview response."""
    authorize_evaluation(actor)
    return list(DEFINITIONS)


def get_records(
    db: Session,
    actor: Principal,
    kpi_key: str,
    *,
    population: Literal["numerator", "denominator"] = "numerator",
    domain_ids: list[int] | None = None,
    domain_scope: Literal["direct", "descendants"] = "direct",
    include_enterprise_shared: bool | None = None,
    include_unassigned: bool | None = None,
    domain_id: int | None = None,
    bucket: Literal["enterprise_shared", "unassigned"] | None = None,
    page: int = 1,
    page_size: int = 25,
    sort_by: Literal["display_name", "id"] = "display_name",
    sort_order: Literal["asc", "desc"] = "asc",
    source_system_ids: list[int] | None = None,
    source_unassigned: bool = False,
) -> DrilldownPage:
    """Return a bounded, freshly evaluated page using the KPI's overview predicates."""
    authorize_evaluation(actor)
    definition = DEFINITIONS_BY_KEY.get(kpi_key)
    if definition is None:
        raise HTTPException(404, "Data Management Maturity KPI not found")
    key = definition.key
    if source_system_ids is not None or source_unassigned:
        if definition.entity_type != "data_asset":
            raise HTTPException(422, "Source System filters require an Asset indicator")
        if source_system_ids is not None and (
            not source_system_ids
            or len(source_system_ids) > 100
            or any(
                identity < 1 or identity > 2_147_483_647 or isinstance(identity, bool)
                for identity in source_system_ids
            )
        ):
            raise HTTPException(422, "Select 1..100 positive Source System identifiers")
        if source_system_ids and source_unassigned:
            raise HTTPException(422, "Select Source System IDs or unassigned Assets")
    if domain_id is not None and bucket is not None:
        raise HTTPException(422, "Choose either domain_id or bucket, not both")
    if page < 1 or page_size < 1 or page_size > 100:
        raise HTTPException(422, "Pagination must use page >= 1 and page_size 1..100")
    if sort_by not in {"display_name", "id"} or sort_order not in {"asc", "desc"}:
        raise HTTPException(422, "Unsupported maturity record sort")

    establish_snapshot(db)
    started = datetime.now(UTC)
    effective_date = datetime.now(UTC).date()
    scope, domains = _resolve_scope(
        db,
        domain_ids,
        domain_scope,
        include_enterprise_shared,
        include_unassigned,
    )
    target_kind: Literal["summary", "domain", "enterprise_shared", "unassigned"] = (
        "summary"
    )
    target_scope = scope
    if domain_id is not None:
        if domain_id not in domains:
            raise HTTPException(404, "Requested Data Domain was not found")
        if domain_id not in scope.domain_ids:
            raise HTTPException(422, "Target Data Domain is outside the resolved scope")
        target_kind = "domain"
        target_scope = ResolvedScope(
            requested_domain_ids=scope.requested_domain_ids,
            domain_scope="direct",
            domain_ids=(domain_id,),
            include_enterprise_shared=False,
            include_unassigned=False,
        )
    elif bucket is not None:
        included = (
            scope.include_enterprise_shared
            if bucket == BUCKET_SHARED
            else scope.include_unassigned
        )
        if not included:
            raise HTTPException(422, "Target bucket is outside the resolved scope")
        target_kind = bucket
        target_scope = ResolvedScope(
            requested_domain_ids=scope.requested_domain_ids,
            domain_scope=scope.domain_scope,
            domain_ids=(),
            include_enterprise_shared=bucket == BUCKET_SHARED,
            include_unassigned=bucket == BUCKET_UNASSIGNED,
        )

    query_scope = target_scope.query_scope()
    entity_query = record_population(key, effective_date, query_scope)
    if source_system_ids is not None or source_unassigned:
        # Narrow the complete eligible population before calculating either count.
        from app.assets.model import Asset

        statement = select(*entity_query.c).join(
            Asset, Asset.id == entity_query.c.entity_id
        )
        statement = statement.where(
            Asset.source_system_id.is_(None)
            if source_unassigned
            else Asset.source_system_id.in_(source_system_ids or [])
        )
        entity_query = statement.subquery("maturity_source_records")
    owner_metric = key == "data_assets_without_effective_data_owner"
    aggregate_columns = (
        ("numerator", "owner_integrity_error") if owner_metric else ("numerator",)
    )
    try:
        groups = grouped_counts(db, entity_query, query_scope, aggregate_columns)
    except DBAPIError:
        if owner_metric:
            logger.exception(
                "Data Management Maturity ownership drill-down failed during recursive Asset traversal"
            )
            raise HTTPException(
                status_code=503,
                detail="Data Owner completeness could not be evaluated safely",
            ) from None
        raise
    if owner_metric and any(bool(row.owner_integrity_error) for row in groups):
        logger.error(
            "Data Management Maturity found an invalid nearest Asset owner assignment during drill-down"
        )
        raise HTTPException(
            status_code=503,
            detail="Data Owner completeness could not be evaluated safely",
        )
    numerator = sum(int(row.row_count) for row in groups if bool(row.numerator))
    denominator = sum(int(row.row_count) for row in groups)
    metric = _metric(key, numerator, denominator)

    filtered = apply_scope(
        select(*entity_query.c), entity_query, query_scope
    ).subquery()
    matching = (
        filtered.c.numerator.is_(True)
        if population == "numerator"
        else filtered.c.entity_id.is_not(None)
    )
    try:
        total = int(
            db.scalar(select(func.count()).select_from(filtered).where(matching)) or 0
        )
        sort_columns = (
            (filtered.c.display_name, filtered.c.entity_id)
            if sort_by == "display_name"
            else (filtered.c.entity_id,)
        )
        ordering = [
            column.asc() if sort_order == "asc" else column.desc()
            for column in sort_columns
        ]
        rows = db.execute(
            select(*filtered.c)
            .where(matching)
            .order_by(*ordering)
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    except DBAPIError:
        if owner_metric:
            logger.exception(
                "Data Management Maturity ownership records failed during recursive Asset traversal"
            )
            raise HTTPException(
                status_code=503,
                detail="Data Owner completeness could not be evaluated safely",
            ) from None
        raise
    records = [
        EntityRecord(
            id=row.entity_id,
            display_name=row.display_name,
            status=str(row.status),
            attribution=_attribution(row.bucket, row.domain_id, domains),
            matches_numerator=bool(row.numerator),
            reason_code=row.reason_code if row.numerator else None,
            reason=row.reason if row.numerator else None,
            context=row.context,
        )
        for row in rows
    ]

    if domain_id is not None:
        applied_scope = AttributionScope(
            kind="domain",
            domain_id=domain_id,
            domain_name=domains[domain_id].name,
            resolved_domain_ids=[domain_id],
            include_enterprise_shared=False,
            include_unassigned=False,
            domain_scope="direct",
        )
    else:
        applied_scope = AttributionScope(
            kind=target_kind,
            resolved_domain_ids=list(target_scope.domain_ids),
            include_enterprise_shared=target_scope.include_enterprise_shared,
            include_unassigned=target_scope.include_unassigned,
            domain_scope=target_scope.domain_scope,
        )
    return DrilldownPage(
        definition=DEFINITIONS_BY_KEY[key],
        population=population,
        applied_scope=applied_scope,
        metric=metric,
        total=total,
        page=page,
        page_size=page_size,
        records=records,
        evaluation=_evaluation(started, effective_date),
        source_system_ids=source_system_ids,
        source_unassigned=source_unassigned,
    )
