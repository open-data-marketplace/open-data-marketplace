"""Checked, deterministic analytical reads over the registered maturity predicates."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import wraps
from typing import Literal, cast

from fastapi import HTTPException
from sqlalchemy import (
    String,
    all_,
    and_,
    case,
    exists,
    func,
    literal,
    or_,
    select,
    union_all,
)
from sqlalchemy.dialects.postgresql import array
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, aliased

from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import UserApplicationDomainResponsibility
from app.assets.model import Asset
from app.authorization.principal import Principal
from app.critical_data_elements.model import CriticalDataElement
from app.data_products.model import DataProduct
from app.domains.model import Domain
from app.source_systems.model import SourceSystem
from app.use_cases.model import UseCase
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User

from . import analysis, service
from .advanced_schemas import (
    ASSET_GAPS,
    PRODUCT_GAPS,
    AnalysisEnvelope,
    AnalysisRequest,
    AssetGap,
    BriefingRequest,
    BriefingResponse,
    CategoryCode,
    ContractCategory,
    ContractDiagnosticsRequest,
    ContractDiagnosticsResponse,
    ContractFinding,
    EntityReference,
    GapCounts,
    GapRecord,
    OverlapRequest,
    OverlapResponse,
    PersonReference,
    ResponsibilitiesRequest,
    ResponsibilitiesResponse,
    ResponsibilityAssignment,
    ResponsibilityContext,
    ResultPagination,
    SourceRow,
    SourcesRequest,
    SourcesResponse,
)
from .definitions import DEFINITIONS_BY_KEY, KpiKey
from .queries import (
    BUCKET_DOMAIN,
    BUCKET_SHARED,
    BUCKET_UNASSIGNED,
    apply_scope,
    asset_population,
    ownership_resolution_cte,
    products_query,
    record_population,
)
from .schemas import (
    AnalysisEvidence,
    EntitySummary,
    GovernanceEntityType,
    ResolvedFilters,
)

logger = logging.getLogger(__name__)
_PATHS = {
    "data_product": "data-products",
    "data_asset": "assets",
    "use_case": "use-cases",
    "critical_data_element": "critical-data-elements",
}
_FLAGS = {
    "data_products_without_consuming_use_cases": (
        "no_consumers",
        "consumer_reason_code",
    ),
    "data_products_without_business_terms": ("no_terms", "term_reason_code"),
    "data_assets_without_description": ("blank_description", "description_reason_code"),
    "data_assets_without_effective_data_owner": (
        "no_effective_owner",
        "owner_reason_code",
    ),
}
_LIMITATIONS = [
    "Current catalogue state only; no historical claims or composite maturity score.",
    "Totals use complete eligible populations; record examples are bounded.",
    "Contractual coverage is not observed runtime consumption.",
    "Diagnostic categories describe observed evidence, not proven causes.",
]
_CATEGORY_DEFINITIONS: dict[CategoryCode, str] = {
    "no_contract_associations": "No Data Use Contract association exists for this Product.",
    "future_contract": "An associated contract starts after the effective UTC date.",
    "expired_contract": "An associated contract ended before the effective UTC date.",
    "pending_product_approval": "An associated Product approval is pending or incomplete.",
    "rejected_evidence": "An associated contract or Product approval is rejected.",
    "proposed_contract": "An associated contract is proposed, not yet approved.",
    "inactive_consuming_use_case": "An associated consuming Use Case is not active.",
}


@dataclass(frozen=True)
class EvaluationContext:
    """All sections in a briefing share one snapshot, clock and resolved scope."""

    started: datetime
    scope: service.ResolvedScope
    domains: dict[int, service.DomainInfo]


def _checked[R: AnalysisEnvelope](
    operation: Callable[..., R],
) -> Callable[..., R]:
    """Authorize before any query, and never leak database errors to any transport."""

    @wraps(operation)
    def checked(db: Session, actor: Principal, request, **kwargs) -> R:
        service.authorize_evaluation(actor)
        # Revalidate typed direct callers too, including models copied with updates.
        request = type(request).model_validate(request.model_dump())
        try:
            service.establish_snapshot(db)
            return operation(db, actor, request, **kwargs)
        except DBAPIError:
            logger.exception("Maturity analytical read failed")
            raise HTTPException(
                503, "Maturity analysis could not be evaluated safely"
            ) from None

    return checked


def _context(db: Session, request: AnalysisRequest, context: EvaluationContext | None):
    """Capture the effective contract date once rather than once per subquery."""
    if context is not None:
        return context
    started = datetime.now(UTC)
    scope, domains = service._resolve_scope(
        db,
        request.domain_ids,
        request.domain_scope,
        request.include_enterprise_shared,
        request.include_unassigned,
    )
    return EvaluationContext(started, scope, domains)


def _envelope(context: EvaluationContext, keys: list[KpiKey]) -> dict:
    """Every analytical receipt declares its scope, clock and versioned definitions."""
    scope = context.scope
    return {
        "applied_scope": ResolvedFilters(
            requested_domain_ids=list(scope.requested_domain_ids),
            resolved_domain_ids=list(scope.domain_ids),
            domain_scope=scope.domain_scope,
            include_enterprise_shared=scope.include_enterprise_shared,
            include_unassigned=scope.include_unassigned,
            kpi_keys=keys,
        ),
        "evaluation": service._evaluation(context.started, context.started.date()),
        "definitions": [DEFINITIONS_BY_KEY[key] for key in keys],
        "limitations": list(_LIMITATIONS),
    }


def _pagination(request, returned: int, total: int) -> ResultPagination:
    """Make exact full totals distinct from a bounded deterministic page."""
    offset = (request.page - 1) * request.page_size
    has_more = offset + returned < total
    return ResultPagination(
        page=request.page,
        page_size=request.page_size,
        returned=returned,
        total=total,
        has_more=has_more,
        complete=offset == 0 and not has_more,
    )


def _scoped(population, context: EvaluationContext):
    """Apply the existing disjoint business-domain attribution before aggregation."""
    return apply_scope(
        select(*population.c), population, context.scope.query_scope()
    ).subquery()


def _validate_integrity(db: Session, population) -> None:
    """An invalid persisted owner must not be silently reported as a missing owner."""
    if "owner_integrity_error" in population.c:
        invalid = db.scalar(select(func.max(population.c.owner_integrity_error)))
        if invalid:
            raise HTTPException(
                503, "Data Owner completeness could not be evaluated safely"
            )


def _gap_record(row, entity_type, keys: list[KpiKey], context) -> GapRecord:
    """Ground links, matched indicators and reason codes in actual selected records."""
    matched: list[KpiKey] = [key for key in keys if bool(getattr(row, _FLAGS[key][0]))]
    return GapRecord(
        entity=EntitySummary(
            entity_type=entity_type,
            entity_id=row.entity_id,
            name=row.display_name,
            status=str(row.status),
            canonical_url=f"/{_PATHS[entity_type]}/{row.entity_id}",
        ),
        attribution=service._attribution(row.bucket, row.domain_id, context.domains),
        matched_kpi_keys=matched,
        reason_codes=list(
            dict.fromkeys(
                str(getattr(row, _FLAGS[key][1]))
                for key in matched
                if getattr(row, _FLAGS[key][1]) is not None
            )
        ),
    )


def _record_order(population, request):
    """Stable identifiers break ties for reproducible direct pagination."""
    columns = [population.c.entity_id]
    if request.sort_by == "display_name":
        columns.insert(0, population.c.display_name)
    return [
        column.asc() if request.sort_order == "asc" else column.desc()
        for column in columns
    ]


@_checked
def find_overlapping_maturity_gaps(
    db: Session,
    actor: Principal,
    request: OverlapRequest,
    *,
    _context_value: EvaluationContext | None = None,
) -> OverlapResponse:
    """Evaluate intersections/unions in SQL; never intersect example pages."""
    context = _context(db, request, _context_value)
    population = _scoped(
        products_query(context.started.date())
        if request.entity_type == "data_product"
        else asset_population(scope=context.scope.query_scope()),
        context,
    )
    flags = [population.c[_FLAGS[key][0]] for key in request.kpi_keys]
    matches = and_(*flags) if request.match_mode == "all_of" else or_(*flags)
    totals = db.execute(
        select(
            func.count().label("eligible"),
            func.coalesce(func.sum(case((matches, 1), else_=0)), 0).label("matching"),
            *(
                func.coalesce(func.sum(case((flag, 1), else_=0)), 0).label(
                    f"flag_{index}"
                )
                for index, flag in enumerate(flags)
            ),
            *(
                [func.max(population.c.owner_integrity_error).label("invalid")]
                if request.entity_type == "data_asset"
                else []
            ),
        )
    ).one()
    if request.entity_type == "data_asset" and totals.invalid:
        raise HTTPException(
            503, "Data Owner completeness could not be evaluated safely"
        )
    eligible, matching = int(totals.eligible), int(totals.matching)
    rows = db.execute(
        select(population)
        .where(matches)
        .order_by(*_record_order(population, request))
        .offset((request.page - 1) * request.page_size)
        .limit(request.page_size)
    ).all()
    percentage, status = service._percentage(matching, eligible)
    return OverlapResponse(
        **_envelope(context, request.kpi_keys),
        request=request,
        eligible_total=eligible,
        matching_total=matching,
        percentage=percentage,
        percentage_status=status,
        indicators=[
            service._metric(key, int(getattr(totals, f"flag_{index}")), eligible)
            for index, key in enumerate(request.kpi_keys)
        ],
        records=[
            _gap_record(row, request.entity_type, request.kpi_keys, context)
            for row in rows
        ],
        pagination=_pagination(request, len(rows), matching),
    )


def _gap_counts(
    eligible: int,
    description: int,
    owner: int,
    both: int,
    selected: list[KpiKey] | None = None,
) -> GapCounts:
    """Reuse the KPI percentage and not-applicable rules for every Source row."""
    keys = set(ASSET_GAPS if selected is None else selected)
    with_description = "data_assets_without_description" in keys
    with_owner = "data_assets_without_effective_data_owner" in keys
    percentage, status = (
        service._percentage(both, eligible)
        if with_description and with_owner
        else (None, "not_applicable")
    )
    return GapCounts(
        eligible_total=eligible,
        missing_description=service._metric(
            "data_assets_without_description", description, eligible
        )
        if with_description
        else None,
        missing_owner=service._metric(
            "data_assets_without_effective_data_owner", owner, eligible
        )
        if with_owner
        else None,
        both_total=both if with_description and with_owner else None,
        both_percentage=percentage,
        percentage_status=status,
    )


@_checked
def summarize_maturity_by_source_system(
    db: Session,
    actor: Principal,
    request: SourcesRequest,
    *,
    _context_value: EvaluationContext | None = None,
) -> SourcesResponse:
    """Group scoped Asset measurements once per platform, retaining its independent default domain context."""
    context = _context(db, request, _context_value)
    selected: list[KpiKey] = [key for key in request.kpi_keys]
    with_owner = "data_assets_without_effective_data_owner" in selected
    with_description = "data_assets_without_description" in selected
    assets = _scoped(
        asset_population(
            include_ownership=with_owner,
            scope=context.scope.query_scope(),
        ),
        context,
    )
    statement = select(assets)
    if request.source_system_ids is not None:
        statement = statement.where(
            assets.c.source_system_id.in_(request.source_system_ids)
        )
    elif request.source_unassigned:
        statement = statement.where(assets.c.source_system_id.is_(None))
    assets = statement.subquery()
    # A multi-domain platform remains one Source System in the selected Asset population.
    groups = (
        select(
            assets.c.source_system_id,
            func.count().label("eligible"),
            func.sum(
                case(
                    (
                        assets.c.blank_description
                        if with_description
                        else literal(False),
                        1,
                    ),
                    else_=0,
                )
            ).label("missing_description"),
            func.sum(case((assets.c.no_effective_owner, 1), else_=0)).label(
                "missing_owner"
            ),
            func.sum(
                case(
                    (
                        assets.c.blank_description & assets.c.no_effective_owner
                        if with_description and with_owner
                        else literal(False),
                        1,
                    ),
                    else_=0,
                )
            ).label("both"),
            func.max(assets.c.owner_integrity_error).label("invalid"),
        )
        .group_by(assets.c.source_system_id)
        .subquery()
    )
    # Keep empty matching Sources visible with an explicit not-applicable denominator.
    sources = select(
        SourceSystem.id.label("source_system_id"),
        SourceSystem.name,
        SourceSystem.data_domain_id.label("domain_id"),
        case(
            (SourceSystem.data_domain_id.is_(None), BUCKET_SHARED), else_=BUCKET_DOMAIN
        ).label("bucket"),
    ).subquery()
    # Asset-domain filters may select a platform outside its own default Data Domain.
    source_scope = apply_scope(
        select(sources.c.source_system_id), sources, context.scope.query_scope()
    )
    scoped_sources = select(sources).where(
        or_(
            sources.c.source_system_id.in_(source_scope),
            sources.c.source_system_id.in_(select(groups.c.source_system_id)),
        )
    )
    if request.source_system_ids is not None:
        scoped_sources = scoped_sources.where(
            sources.c.source_system_id.in_(request.source_system_ids)
        )
    if request.source_unassigned:
        scoped_sources = scoped_sources.where(literal(False))
    sources = scoped_sources.subquery()
    source_rows = select(
        sources.c.source_system_id,
        sources.c.domain_id,
        sources.c.bucket,
        *(
            func.coalesce(groups.c[column], 0).label(column)
            for column in (
                "eligible",
                "missing_description",
                "missing_owner",
                "both",
                "invalid",
            )
        ),
        sources.c.name,
    ).outerjoin(groups, groups.c.source_system_id == sources.c.source_system_id)
    if request.source_system_ids is None:
        unassigned_rows = select(
            groups.c.source_system_id,
            literal(None, type_=Domain.id.type).label("domain_id"),
            literal(BUCKET_UNASSIGNED).label("bucket"),
            *(
                groups.c[column]
                for column in (
                    "eligible",
                    "missing_description",
                    "missing_owner",
                    "both",
                    "invalid",
                )
            ),
            literal("Assets without a Source System").label("name"),
        ).where(groups.c.source_system_id.is_(None))
        groups = union_all(source_rows, unassigned_rows).subquery()
    else:
        groups = source_rows.subquery()
    aggregate = db.execute(
        select(
            func.count().label("source_total"),
            func.sum(groups.c.eligible).label("eligible"),
            func.sum(groups.c.missing_description).label("description"),
            func.sum(groups.c.missing_owner).label("owner"),
            func.sum(groups.c.both).label("both"),
            func.max(groups.c.invalid).label("invalid"),
        )
    ).one()
    if aggregate.invalid:
        raise HTTPException(
            503, "Data Owner completeness could not be evaluated safely"
        )
    selected_sort = groups.c[request.sort_by]
    if request.sort_metric == "percentage":
        selected_sort = selected_sort / func.nullif(groups.c.eligible, 0)
    # Not-applicable percentages follow measured gaps when the largest gap is shown first.
    ordering = (
        selected_sort.asc().nulls_first()
        if request.sort_order == "asc"
        else selected_sort.desc().nulls_last()
    )
    rows = db.execute(
        select(groups)
        .order_by(ordering, func.coalesce(groups.c.source_system_id, -1))
        .offset((request.page - 1) * request.page_size)
        .limit(request.page_size)
    ).all()
    return SourcesResponse(
        **_envelope(context, selected),
        request=request,
        totals=_gap_counts(
            int(aggregate.eligible or 0),
            int(aggregate.description or 0),
            int(aggregate.owner or 0),
            int(aggregate.both or 0),
            selected,
        ),
        source_total=int(aggregate.source_total),
        rows=[
            SourceRow(
                **_gap_counts(
                    int(row.eligible),
                    int(row.missing_description),
                    int(row.missing_owner),
                    int(row.both),
                    selected,
                ).model_dump(),
                source_system_id=row.source_system_id,
                name=row.name
                if row.source_system_id is not None
                else "Assets without a Source System",
                canonical_url=f"/source-systems/{row.source_system_id}"
                if row.source_system_id is not None
                else None,
                attribution=service._attribution(
                    row.bucket, row.domain_id, context.domains
                ),
                source_unassigned=row.source_system_id is None,
            )
            for row in rows
        ],
        pagination=_pagination(request, len(rows), int(aggregate.source_total)),
    )


def _category_predicates(contracts, effective_date):
    """Independent observed evidence flags intentionally allow overlapping categories."""
    return {
        "future_contract": contracts.c.start_date > effective_date,
        "expired_contract": contracts.c.end_date < effective_date,
        "pending_product_approval": contracts.c.approval_status.not_in(
            ("approved", "rejected")
        ),
        "rejected_evidence": (contracts.c.approval_status == "rejected")
        | (contracts.c.contract_status == "rejected"),
        "proposed_contract": contracts.c.contract_status == "proposed",
        "inactive_consuming_use_case": contracts.c.use_case_status != "active",
    }


def _contract_categories(products, contracts, effective_date):
    """Count Products via correlated EXISTS rather than multiplying contract associations."""
    association = contracts.c.product_id == products.c.entity_id
    predicates = _category_predicates(contracts, effective_date)
    return {
        "no_contract_associations": ~exists(
            select(1).select_from(contracts).where(association)
        ),
        **{
            code: exists(select(1).select_from(contracts).where(association, predicate))
            for code, predicate in predicates.items()
        },
    }


def _contract_item(row, effective_date) -> AnalysisEvidence:
    """Share exclusion reasons with individual explanations; omit contract narratives."""
    reason = analysis._contract_reason(row, effective_date)
    return AnalysisEvidence(
        kind="contract_product_association",
        evidence_id=row.association_id,
        summary=f"Contract {row.contract_id} for Use Case {row.use_case_id}",
        qualifies=reason is None,
        reason_code=reason or "current_contractual_consumer",
        details={
            "contract_id": row.contract_id,
            "contract_status": str(row.contract_status),
            "product_approval_status": str(row.approval_status),
            "start_date": row.start_date.isoformat(),
            "end_date": row.end_date.isoformat() if row.end_date else None,
            "use_case_id": row.use_case_id,
            "use_case_status": str(row.use_case_status),
            "use_case_domain_id": row.use_case_domain_id,
            "cross_domain": row.use_case_domain_id != row.product_domain_id,
        },
    )


@_checked
def summarize_contract_coverage_gaps(
    db: Session,
    actor: Principal,
    request: ContractDiagnosticsRequest,
    *,
    _context_value: EvaluationContext | None = None,
) -> ContractDiagnosticsResponse:
    """Explain aggregate uncovered Products without confusing evidence with root causes."""
    context = _context(db, request, _context_value)
    products = _scoped(products_query(context.started.date()), context)
    contracts = analysis._contract_query(None, context.started.date()).subquery()
    flags = _contract_categories(products, contracts, context.started.date())
    uncovered = (
        select(products, *(flag.label(code) for code, flag in flags.items()))
        .where(products.c.no_consumers.is_(True))
        .subquery()
    )
    eligible = int(db.scalar(select(func.count()).select_from(products)) or 0)
    aggregate = db.execute(
        select(
            func.count().label("total"),
            *(
                func.coalesce(func.sum(case((uncovered.c[code], 1), else_=0)), 0).label(
                    code
                )
                for code in flags
            ),
        )
    ).one()
    page_query = select(uncovered)
    if request.category:
        page_query = page_query.where(uncovered.c[request.category].is_(True))
    total = (
        int(getattr(aggregate, request.category))
        if request.category
        else int(aggregate.total)
    )
    rows = db.execute(
        page_query.order_by(*_record_order(uncovered, request))
        .offset((request.page - 1) * request.page_size)
        .limit(request.page_size)
    ).all()
    # One windowed query bounds evidence per Product, independent of the page length.
    ids = [row.entity_id for row in rows]
    ranked = (
        select(
            contracts,
            func.row_number()
            .over(
                partition_by=contracts.c.product_id, order_by=contracts.c.association_id
            )
            .label("rank"),
            func.count()
            .over(partition_by=contracts.c.product_id)
            .label("evidence_total"),
        )
        .where(contracts.c.product_id.in_(ids))
        .subquery()
    )
    evidence_rows = (
        db.execute(
            select(ranked)
            .where(ranked.c.rank <= request.evidence_limit)
            .order_by(ranked.c.product_id, ranked.c.association_id)
        ).all()
        if ids
        else []
    )
    evidence_by_product: dict[int, list[AnalysisEvidence]] = {}
    evidence_totals: dict[int, int] = {}
    for row in evidence_rows:
        evidence_by_product.setdefault(row.product_id, []).append(
            _contract_item(row, context.started.date())
        )
        evidence_totals[row.product_id] = int(row.evidence_total)
    keys: list[KpiKey] = ["data_products_without_consuming_use_cases"]
    return ContractDiagnosticsResponse(
        **_envelope(context, keys),
        request=request,
        eligible_total=eligible,
        uncovered_total=int(aggregate.total),
        categories=[
            ContractCategory(
                code=code,
                definition=definition,
                product_total=int(getattr(aggregate, code)),
            )
            for code, definition in _CATEGORY_DEFINITIONS.items()
        ],
        records=[
            ContractFinding(
                record=_gap_record(row, "data_product", keys, context),
                categories=[
                    code for code in _CATEGORY_DEFINITIONS if bool(getattr(row, code))
                ],
                evidence=evidence_by_product.get(row.entity_id, []),
                evidence_total=evidence_totals.get(row.entity_id, 0),
                evidence_truncated=evidence_totals.get(row.entity_id, 0)
                > request.evidence_limit,
            )
            for row in rows
        ],
        pagination=_pagination(request, len(rows), total),
    )


def _responsibility_entities(
    request: ResponsibilitiesRequest, context: EvaluationContext
):
    """Project only bounded finding identities and the canonical role-bearing parents."""
    selections = []
    for entity_type, key, model, owner_column in (
        ("data_asset", "data_assets_without_description", Asset, Asset.data_owner_id),
        (
            "data_product",
            "data_products_without_consuming_use_cases",
            DataProduct,
            DataProduct.data_product_owner_id,
        ),
        (
            "use_case",
            "use_cases_without_meaningful_business_value",
            UseCase,
            UseCase.use_case_owner_id,
        ),
        (
            "critical_data_element",
            "approved_cdes",
            CriticalDataElement,
            CriticalDataElement.steward_id,
        ),
    ):
        identities = [
            item.entity_id
            for item in request.entities
            if item.entity_type == entity_type
        ]
        if not identities:
            continue
        population = record_population(
            key, context.started.date(), context.scope.query_scope()
        )
        statement = (
            select(
                literal(entity_type).label("entity_type"),
                population.c.entity_id,
                population.c.display_name,
                population.c.status.cast(String).label("status"),
                population.c.domain_id,
                population.c.bucket,
                owner_column.label("owner_id"),
                (
                    Asset.source_system_id
                    if entity_type == "data_asset"
                    # Every responsibility family keeps Source identity nullable but integer-typed.
                    else literal(None, type_=SourceSystem.id.type)
                ).label("source_system_id"),
            )
            .join(model, model.id == population.c.entity_id)
            .where(population.c.entity_id.in_(identities))
        )
        selections.append(
            apply_scope(statement, population, context.scope.query_scope())
        )
    return union_all(*selections).cte("maturity_responsibility_entities")


def _assignment_query(
    entities, role, owner, scope, origin, source_type, source_id, accountability
):
    """Normalize explicitly modeled assignments for one batched people projection."""
    return select(
        entities.c.entity_type,
        entities.c.entity_id,
        role.label("role"),
        owner.label("user_id"),
        literal(scope).label("assignment_scope"),
        origin.label("origin"),
        literal(source_type).label("source_entity_type"),
        source_id.label("source_entity_id"),
        (
            literal(accountability)
            if isinstance(accountability, str)
            else accountability
        ).label("accountability"),
    ).select_from(entities)


def _assignment_candidates(
    entities, asset_ids: tuple[int, ...], context: EvaluationContext
):
    """Keep Data Owner, domain stewardship and technical custody inheritance separate."""
    direct_role = case(
        (entities.c.entity_type == "data_product", "data_product_owner"),
        (entities.c.entity_type == "use_case", "use_case_owner"),
        else_="cde_steward",
    )
    queries = [
        _assignment_query(
            entities,
            direct_role,
            entities.c.owner_id,
            "Entity",
            literal("direct"),
            "entity",
            entities.c.entity_id,
            case(
                (entities.c.entity_type == "critical_data_element", "supporting"),
                else_="established",
            ),
        ).where(
            entities.c.entity_type != "data_asset", entities.c.owner_id.is_not(None)
        ),
        _assignment_query(
            entities,
            literal("data_domain_owner"),
            Domain.functional_owner_id,
            "Data Domain",
            literal("related"),
            "data_domain",
            Domain.id,
            "established",
        ).join(Domain, Domain.id == entities.c.domain_id),
        _assignment_query(
            entities,
            case(
                (UserDomainResponsibility.role == "steward", "data_steward"),
                else_=UserDomainResponsibility.role.cast(String),
            ),
            UserDomainResponsibility.user_id,
            "Data Domain",
            literal("related"),
            "data_domain",
            UserDomainResponsibility.domain_id,
            "supporting",
        )
        .join(
            UserDomainResponsibility,
            UserDomainResponsibility.domain_id == entities.c.domain_id,
        )
        .where(UserDomainResponsibility.role.in_(("steward", "lead_data_steward"))),
        _assignment_query(
            entities,
            literal("application_owner"),
            SourceSystem.application_owner_id,
            "Source System",
            literal("related"),
            "source_system",
            SourceSystem.id,
            "supporting",
        )
        .join(SourceSystem, SourceSystem.id == entities.c.source_system_id)
        .where(SourceSystem.application_owner_id.is_not(None)),
    ]
    # Explicit domain-owner responsibility assignments supplement the canonical Domain owner.
    queries.append(
        _assignment_query(
            entities,
            literal("data_domain_owner"),
            UserDomainResponsibility.user_id,
            "Data Domain",
            literal("related"),
            "data_domain",
            UserDomainResponsibility.domain_id,
            "established",
        )
        .join(
            UserDomainResponsibility,
            UserDomainResponsibility.domain_id == entities.c.domain_id,
        )
        .where(UserDomainResponsibility.role == "data_domain_owner")
    )
    if asset_ids:
        nearest = ownership_resolution_cte(
            context.scope.query_scope(), asset_ids=asset_ids, assignments=True
        )
        queries.append(
            _assignment_query(
                entities,
                literal("data_owner"),
                nearest.c.owner_id,
                "Asset",
                case((nearest.c.depth == 0, "direct"), else_="inherited"),
                "data_asset",
                nearest.c.source_asset_id,
                "established",
            ).join(
                nearest,
                (entities.c.entity_type == "data_asset")
                & (nearest.c.asset_id == entities.c.entity_id),
            )
        )

        # Custodians cover their assigned Application Domain and descendants, never siblings.
        app = aliased(ApplicationDomain)
        ancestor = aliased(ApplicationDomain)
        roots = (
            select(
                entities.c.entity_id,
                SourceSystem.application_domain_id.label("origin_id"),
                app.id.label("ancestor_id"),
                app.parent_application_domain_id.label("parent_id"),
                array([app.id]).label("visited"),
            )
            .select_from(entities)
            .join(SourceSystem, SourceSystem.id == entities.c.source_system_id)
            .join(app, app.id == SourceSystem.application_domain_id)
            .where(entities.c.entity_type == "data_asset")
        )
        ancestors = roots.cte("maturity_custody_ancestors", recursive=True)
        ancestors = ancestors.union_all(
            select(
                ancestors.c.entity_id,
                ancestors.c.origin_id,
                ancestor.id,
                ancestor.parent_application_domain_id,
                func.array_append(ancestors.c.visited, ancestor.id),
            )
            .join(ancestor, ancestor.id == ancestors.c.parent_id)
            .where(ancestor.id != all_(ancestors.c.visited))
        )
        queries.append(
            _assignment_query(
                entities,
                literal("data_custodian"),
                UserApplicationDomainResponsibility.user_id,
                "Application Domain",
                case(
                    (ancestors.c.origin_id == ancestors.c.ancestor_id, "related"),
                    else_="inherited",
                ),
                "application_domain",
                ancestors.c.ancestor_id,
                "supporting",
            )
            .join(
                ancestors,
                (ancestors.c.entity_id == entities.c.entity_id)
                & (entities.c.entity_type == "data_asset"),
            )
            .join(
                UserApplicationDomainResponsibility,
                UserApplicationDomainResponsibility.application_domain_id
                == ancestors.c.ancestor_id,
            )
            .where(UserApplicationDomainResponsibility.role == "data_custodian")
        )
    candidates = union_all(*queries).subquery()
    return select(candidates).distinct().subquery()


@_checked
def get_maturity_responsibility_context(
    db: Session,
    actor: Principal,
    request: ResponsibilitiesRequest,
    *,
    _context_value: EvaluationContext | None = None,
) -> ResponsibilitiesResponse:
    """Resolve current assignments for findings without disclosing a user directory."""
    context = _context(db, request, _context_value)
    entities = _responsibility_entities(request, context)
    rows = db.execute(select(entities)).all()
    if len(rows) != len(request.entities):
        raise HTTPException(
            404, "One or more eligible findings were not found in the applied scope"
        )
    asset_ids = tuple(row.entity_id for row in rows if row.entity_type == "data_asset")
    # Invalid nearest assignments retain the existing safe-error treatment.
    if asset_ids:
        assets = asset_population(scope=context.scope.query_scope())
        selected = select(assets).where(assets.c.entity_id.in_(asset_ids)).subquery()
        _validate_integrity(db, selected)
    candidates = _assignment_candidates(entities, asset_ids, context)
    ranked = select(
        candidates,
        func.count()
        .over(partition_by=(candidates.c.entity_type, candidates.c.entity_id))
        .label("assignment_total"),
        func.row_number()
        .over(
            partition_by=(candidates.c.entity_type, candidates.c.entity_id),
            order_by=(
                candidates.c.role,
                candidates.c.user_id,
                candidates.c.source_entity_id,
            ),
        )
        .label("rank"),
    ).subquery()
    people = db.execute(
        select(
            ranked,
            User.id.label("person_id"),
            User.display_name,
            User.firstname,
            User.lastname,
            User.username,
            User.is_disabled,
        )
        .join(User, User.id == ranked.c.user_id)
        .where(ranked.c.rank <= 50)
    ).all()
    assignments: dict[tuple[str, int], list[ResponsibilityAssignment]] = {}
    totals: dict[tuple[str, int], int] = {}
    for row in people:
        identity = (row.entity_type, row.entity_id)
        assignments.setdefault(identity, []).append(
            ResponsibilityAssignment(
                role=row.role,
                person=PersonReference(
                    id=row.person_id,
                    display_name=row.display_name
                    or f"{row.firstname} {row.lastname}".strip()
                    or row.username,
                    is_disabled=row.is_disabled,
                ),
                assignment_scope=row.assignment_scope,
                origin=row.origin,
                source_entity_type=row.entity_type
                if row.source_entity_type == "entity"
                else row.source_entity_type,
                source_entity_id=row.source_entity_id,
                accountability=row.accountability,
            )
        )
        totals[identity] = int(row.assignment_total)
    # Missing roles and conflicts use all assignments, not the bounded people page.
    role_counts = {
        (row.entity_type, row.entity_id, row.role): int(row.people)
        for row in db.execute(
            select(
                candidates.c.entity_type,
                candidates.c.entity_id,
                candidates.c.role,
                func.count(func.distinct(candidates.c.user_id)).label("people"),
            ).group_by(
                candidates.c.entity_type, candidates.c.entity_id, candidates.c.role
            )
        ).all()
    }
    by_id = {(row.entity_type, row.entity_id): row for row in rows}
    records = []
    for reference in request.entities:
        identity = (reference.entity_type, reference.entity_id)
        row = by_id[identity]
        items = assignments.get(identity, [])
        role = {
            "data_asset": "data_owner",
            "data_product": "data_product_owner",
            "use_case": "use_case_owner",
            "critical_data_element": "cde_steward",
        }[row.entity_type]
        owner_count = (
            role_counts.get((*identity, "data_owner"), 0)
            if row.entity_type == "data_asset"
            else int(row.owner_id is not None)
        )
        status = (
            "missing"
            if owner_count == 0
            else ("assigned" if owner_count == 1 else "conflicting")
        )
        expected = [role]
        if row.domain_id is not None:
            expected += ["data_domain_owner", "lead_data_steward", "data_steward"]
        if row.source_system_id is not None:
            expected += ["application_owner", "data_custodian"]
        records.append(
            ResponsibilityContext(
                entity=EntitySummary(
                    entity_type=row.entity_type,
                    entity_id=row.entity_id,
                    name=row.display_name,
                    status=str(row.status),
                    canonical_url=f"/{_PATHS[row.entity_type]}/{row.entity_id}",
                ),
                attribution=service._attribution(
                    row.bucket, row.domain_id, context.domains
                ),
                ownership_status=status,
                assignments=items,
                missing_roles=[
                    role
                    for role in expected
                    if not role_counts.get((*identity, role), 0)
                ],
                assignment_total=totals.get(identity, 0),
                assignments_truncated=totals.get(identity, 0) > len(items),
            )
        )
    return ResponsibilitiesResponse(
        **_envelope(context, []),
        request=request,
        records=records,
        entity_total=len(records),
        assignment_total=sum(totals.values()),
    )


def _optional_section[T](
    name: str,
    errors: dict[str, str],
    operation: Callable[[], T],
) -> T | None:
    """Keep independent evidence available when an optional analytical section fails."""
    try:
        return operation()
    except HTTPException as error:
        if error.status_code != 503:
            raise
        errors[name] = (
            "This section could not be evaluated safely; no substitute counts were generated."
        )
        return None


@_checked
def prepare_domain_maturity_briefing(
    db: Session,
    actor: Principal,
    request: BriefingRequest,
) -> BriefingResponse:
    """Compose deterministic current evidence for one explicitly selected Domain review."""
    selection = AnalysisRequest(
        domain_ids=[request.domain_id],
        domain_scope=request.domain_scope,
        include_enterprise_shared=False,
        include_unassigned=False,
    )
    context = _context(db, selection, None)
    keys = list(
        service._selected_keys(
            [str(key) for key in request.kpi_keys]
            if request.kpi_keys is not None
            else None
        )
    )
    overview = service.get_overview(
        db,
        actor,
        **selection.model_dump(),
        kpi_keys=[str(key) for key in keys],
        _evaluation_started_at=context.started,
    )
    errors: dict[str, str] = {}
    overlaps = []
    for entity_type, compatible in (
        ("data_product", PRODUCT_GAPS),
        ("data_asset", ASSET_GAPS),
    ):
        if set(compatible).issubset(keys):
            overlap = _optional_section(
                "overlaps",
                errors,
                lambda entity_type=entity_type, compatible=compatible: (
                    find_overlapping_maturity_gaps(
                        db,
                        actor,
                        OverlapRequest(
                            **selection.model_dump(),
                            entity_type=cast(
                                Literal["data_product", "data_asset"], entity_type
                            ),
                            kpi_keys=list(compatible),
                            page_size=request.example_limit,
                            sort_order="asc",
                        ),
                        _context_value=context,
                    )
                ),
            )
            if overlap is not None:
                overlaps.append(overlap)
    sources = (
        _optional_section(
            "sources",
            errors,
            lambda: summarize_maturity_by_source_system(
                db,
                actor,
                SourcesRequest(
                    **selection.model_dump(),
                    page_size=request.example_limit,
                    kpi_keys=[cast(AssetGap, key) for key in keys if key in ASSET_GAPS],
                ),
                _context_value=context,
            ),
        )
        if set(ASSET_GAPS).intersection(keys)
        else None
    )
    diagnostics = (
        _optional_section(
            "contract_diagnostics",
            errors,
            lambda: summarize_contract_coverage_gaps(
                db,
                actor,
                ContractDiagnosticsRequest(
                    **selection.model_dump(),
                    page_size=request.example_limit,
                    evidence_limit=1,
                ),
                _context_value=context,
            ),
        )
        if PRODUCT_GAPS[0] in keys
        else None
    )
    findings: list[GapRecord] = []
    seen = set()
    # Deterministic examples prioritize supported overlapping gaps, then uncovered Products.
    candidates = [record for overlap in overlaps for record in overlap.records]
    if diagnostics:
        candidates += [item.record for item in diagnostics.records]
    for item in candidates:
        identity = (item.entity.entity_type, item.entity.entity_id)
        if identity not in seen and len(findings) < request.example_limit:
            findings.append(item)
            seen.add(identity)
    # Include other selected gap populations when overlap examples did not fill the bound.
    for key in keys:
        if len(findings) >= request.example_limit or key == "approved_cdes":
            continue
        population = _scoped(
            record_population(key, context.started.date(), context.scope.query_scope()),
            context,
        )
        rows = db.execute(
            select(population)
            .where(population.c.numerator.is_(True))
            .order_by(population.c.display_name, population.c.entity_id)
            .limit(request.example_limit)
        ).all()
        for row in rows:
            entity_type = cast(
                GovernanceEntityType, DEFINITIONS_BY_KEY[key].entity_type
            )
            identity = (entity_type, row.entity_id)
            if identity in seen or len(findings) >= request.example_limit:
                continue
            findings.append(
                GapRecord(
                    entity=EntitySummary(
                        entity_type=entity_type,
                        entity_id=row.entity_id,
                        name=row.display_name,
                        status=str(row.status),
                        canonical_url=f"/{_PATHS[entity_type]}/{row.entity_id}",
                    ),
                    attribution=service._attribution(
                        row.bucket, row.domain_id, context.domains
                    ),
                    matched_kpi_keys=[key],
                    reason_codes=[row.reason_code] if row.reason_code else [],
                )
            )
            seen.add(identity)
    responsibilities = (
        _optional_section(
            "responsibilities",
            errors,
            lambda: get_maturity_responsibility_context(
                db,
                actor,
                ResponsibilitiesRequest(
                    **selection.model_dump(),
                    entities=[
                        EntityReference(
                            entity_type=item.entity.entity_type,
                            entity_id=item.entity.entity_id,
                        )
                        for item in findings
                    ],
                ),
                _context_value=context,
            ),
        )
        if findings
        else None
    )
    questions = []
    if any(
        metric.numerator
        for metric in overview.summary
        if metric.kpi_key != "approved_cdes"
    ):
        questions.append(
            "Suggested discussion: which recorded gaps should the assigned owners and supporting stewards investigate first?"
        )
    if diagnostics and diagnostics.uncovered_total:
        questions.append(
            "Suggested discussion: what contractual evidence should be reviewed before drawing conclusions about Product coverage?"
        )
    result = BriefingResponse(
        **_envelope(context, keys),
        request=request,
        domain_id=request.domain_id,
        domain_name=context.domains[request.domain_id].name,
        overview=overview,
        overlaps=overlaps,
        sources=sources,
        contract_diagnostics=diagnostics,
        responsibilities=responsibilities,
        representative_findings=findings,
        example_selection="Bounded distinct examples: overlaps first, then uncovered Products, then selected gap populations; names and IDs break ties.",
        suggested_discussion_questions=questions,
        section_availability={
            "overview": "available",
            "overlaps": "available" if overlaps else "not_selected",
            "sources": "available" if sources is not None else "not_selected",
            "contract_diagnostics": "available"
            if diagnostics is not None
            else "not_selected",
            "responsibilities": "available"
            if responsibilities is not None
            else "not_selected",
        },
        section_errors=errors,
    )
    for section in errors:
        result.section_availability[section] = "unavailable"
    if errors:
        result.limitations.append(
            "This briefing is partial: inspect section_availability and section_errors."
        )
    # One receipt declares a common evaluation interval across every composed section.
    evaluation = service._evaluation(context.started, context.started.date())
    result.evaluation = evaluation
    result.overview.evaluation = evaluation
    for section in [
        *result.overlaps,
        result.sources,
        result.contract_diagnostics,
        result.responsibilities,
    ]:
        if section is not None:
            section.evaluation = evaluation
    return result
