"""Deterministic, bounded evidence for maturity explanations and entity context."""

import logging
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy import Boolean, case, func, literal, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.assets.ownership_service import resolve_ownership
from app.authorization.principal import Principal
from app.business_terms.models.term import BusinessTerm
from app.business_values.model import BusinessValue
from app.critical_data_elements.model import CriticalDataElement
from app.data_management_maturity import service
from app.data_management_maturity.definitions import DEFINITIONS_BY_KEY, KpiKey
from app.data_management_maturity.queries import (
    BUCKET_DOMAIN,
    BUCKET_SHARED,
    BUCKET_UNASSIGNED,
    business_term_link_qualifies,
    contract_qualifies,
    meaningful_business_value,
    meaningful_business_value_checks,
    record_population,
)
from app.data_management_maturity.schemas import (
    AnalysisEvidence,
    AttributionScope,
    ContextSection,
    ContextSectionName,
    EntitySummary,
    EvidencePagination,
    ExplanationReason,
    GovernanceContext,
    GovernanceEntityType,
    RecordExplanation,
)
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductBusinessTerm,
    DataProductUseCase,
)
from app.data_use_contracts.models import DataUseContract, DataUseContractDataProduct
from app.domains.model import Domain
from app.source_systems.model import SourceSystem
from app.use_cases.model import UseCase
from app.users.model import User

_MAX_LIMIT = 100
logger = logging.getLogger(__name__)
_ENTITY_MODELS: dict[GovernanceEntityType, type] = {
    "use_case": UseCase,
    "data_product": DataProduct,
    "data_asset": Asset,
    "critical_data_element": CriticalDataElement,
}
_KPI_ENTITY_TYPES: dict[KpiKey, GovernanceEntityType] = {
    "use_cases_without_meaningful_business_value": "use_case",
    "data_products_without_consuming_use_cases": "data_product",
    "data_assets_without_description": "data_asset",
    "data_assets_without_effective_data_owner": "data_asset",
    "data_products_without_business_terms": "data_product",
    "approved_cdes": "critical_data_element",
}
_CONTEXT_SECTIONS: dict[GovernanceEntityType, tuple[ContextSectionName, ...]] = {
    "use_case": ("business_values", "data_use_contracts"),
    "data_product": (
        "data_use_contracts",
        "consuming_use_cases",
        "discovery_use_cases",
        "business_terms",
        "assets",
    ),
    "data_asset": ("source_system", "attribution", "ownership", "containment"),
    "critical_data_element": ("business_terms", "designation", "approval"),
}


def _validate_page(offset: int, limit: int) -> None:
    if offset < 0 or limit < 1 or limit > _MAX_LIMIT:
        raise HTTPException(
            422, "Evidence pagination requires offset >= 0 and limit 1..100"
        )


def _paginate(
    db: Session,
    query,
    offset: int,
    limit: int,
    make_item: Callable[[Any], AnalysisEvidence],
) -> tuple[list[AnalysisEvidence], EvidencePagination]:
    """Count complete evidence independently of the bounded returned page."""
    total = int(
        db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
        or 0
    )
    rows = db.execute(
        query.order_by(query.selected_columns[0].asc()).offset(offset).limit(limit)
    ).all()
    items = [make_item(row) for row in rows]
    has_more = offset + len(items) < total
    return items, EvidencePagination(
        offset=offset,
        limit=limit,
        returned=len(items),
        total=total,
        has_more=has_more,
        complete=offset == 0 and not has_more,
    )


def _entity_summary(db: Session, entity_type: GovernanceEntityType, entity_id: int):
    """Load only the public identity, lifecycle and direct attribution fields."""
    if entity_type == "use_case":
        query = select(
            UseCase.id,
            UseCase.name,
            UseCase.status,
            UseCase.domain_id,
            literal(BUCKET_DOMAIN).label("bucket"),
        ).where(UseCase.id == entity_id)
    elif entity_type == "data_product":
        query = select(
            DataProduct.id,
            DataProduct.name,
            DataProduct.status,
            DataProduct.domain_id,
            literal(BUCKET_DOMAIN).label("bucket"),
        ).where(DataProduct.id == entity_id)
    elif entity_type == "data_asset":
        query = (
            select(
                Asset.id,
                func.coalesce(Asset.display_name, Asset.name).label("name"),
                Asset.status,
                Asset.effective_domain_id.label("domain_id"),
                case(
                    (
                        Asset.resolved_domain_kind == "unassigned",
                        literal(BUCKET_UNASSIGNED),
                    ),
                    (
                        Asset.resolved_domain_kind == "enterprise_shared",
                        literal(BUCKET_SHARED),
                    ),
                    else_=literal(BUCKET_DOMAIN),
                ).label("bucket"),
            )
            .outerjoin(SourceSystem, SourceSystem.id == Asset.source_system_id)
            .where(Asset.id == entity_id)
        )
    else:
        query = (
            select(
                CriticalDataElement.id,
                BusinessTerm.name,
                CriticalDataElement.status,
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
            .where(CriticalDataElement.id == entity_id)
        )
    row = db.execute(query).first()
    if row is None:
        raise HTTPException(404, "Governance record not found")
    return row


def _summary(row, entity_type: GovernanceEntityType) -> EntitySummary:
    paths = {
        "use_case": "use-cases",
        "data_product": "data-products",
        "data_asset": "assets",
        "critical_data_element": "critical-data-elements",
    }
    return EntitySummary(
        entity_type=entity_type,
        entity_id=row.id,
        name=row.name,
        status=str(row.status),
        canonical_url=f"/{paths[entity_type]}/{row.id}",
    )


def _applied_scope(db: Session, row) -> AttributionScope:
    domain = db.get(Domain, row.domain_id) if row.domain_id is not None else None
    if row.bucket == BUCKET_DOMAIN:
        if domain is None:
            raise HTTPException(
                503, "A governance record has invalid Data Domain attribution"
            )
        return AttributionScope(
            kind="domain",
            domain_id=domain.id,
            domain_name=domain.name,
            resolved_domain_ids=[domain.id],
            include_enterprise_shared=False,
            include_unassigned=False,
            domain_scope="direct",
        )
    return AttributionScope(
        kind=row.bucket,
        resolved_domain_ids=[],
        include_enterprise_shared=row.bucket == BUCKET_SHARED,
        include_unassigned=row.bucket == BUCKET_UNASSIGNED,
        domain_scope="direct",
    )


def _evaluation(started: datetime, effective_date: date):
    return service._evaluation(started, effective_date)


def _reason(code: str, message: str) -> ExplanationReason:
    return ExplanationReason(code=code, message=message)


def _business_value_evidence(db: Session, entity_id: int, offset: int, limit: int):
    checks = meaningful_business_value_checks()
    query = select(
        BusinessValue.id,
        BusinessValue.name,
        BusinessValue.value_type,
        BusinessValue.estimated_value,
        BusinessValue.unit,
        BusinessValue.frequency,
        BusinessValue.recurrence_period,
        BusinessValue.description,
        BusinessValue.category,
        BusinessValue.impact,
        BusinessValue.source,
        meaningful_business_value().label("meaningful"),
        checks["structurally_complete"].label("structurally_complete"),
        checks["informative_name"].label("informative_name"),
        checks["informative_description"].label("informative_description"),
        checks["informative_unit"].label("informative_unit"),
        checks["measurement_shape_valid"].label("measurement_shape_valid"),
        checks["recurrence_valid"].label("recurrence_valid"),
    ).where(BusinessValue.use_case_id == entity_id)

    def item(row):
        return AnalysisEvidence(
            kind="business_value",
            evidence_id=row.id,
            summary=row.name,
            qualifies=bool(row.meaningful),
            reason_code="meaningful_business_value"
            if row.meaningful
            else "incomplete_business_value",
            details={
                "value_type": str(row.value_type),
                "estimated_value": float(row.estimated_value)
                if row.estimated_value is not None
                else None,
                "unit": row.unit,
                "name_informative": bool(row.informative_name),
                "description_informative": bool(row.informative_description),
                "unit_informative": bool(row.informative_unit),
                "measurement_shape_valid": bool(row.measurement_shape_valid),
                "structurally_complete": bool(row.structurally_complete),
                "recurrence_valid": bool(row.recurrence_valid),
                "category": str(row.category) if row.category is not None else None,
                "impact": str(row.impact) if row.impact is not None else None,
                "source": str(row.source) if row.source is not None else None,
                "frequency": str(row.frequency),
                "recurrence_period": str(row.recurrence_period)
                if row.recurrence_period is not None
                else None,
            },
        )

    return _paginate(db, query, offset, limit, item)


def _contract_query(product_id: int | None, effective_date: date):
    """Project compact contractual evidence for one Product or a checked batch."""
    statement = (
        select(
            DataUseContractDataProduct.data_product_id.label("product_id"),
            DataUseContractDataProduct.id.label("association_id"),
            DataUseContract.id.label("contract_id"),
            DataUseContract.status.label("contract_status"),
            DataUseContract.start_date,
            DataUseContract.end_date,
            DataUseContractDataProduct.approval_status,
            DataUseContractDataProduct.approved_or_rejected_at,
            UseCase.id.label("use_case_id"),
            UseCase.name.label("use_case_name"),
            UseCase.status.label("use_case_status"),
            UseCase.domain_id.label("use_case_domain_id"),
            DataProduct.domain_id.label("product_domain_id"),
            contract_qualifies(effective_date).label("qualifies"),
        )
        .join(
            DataUseContract,
            DataUseContract.id == DataUseContractDataProduct.data_use_contract_id,
        )
        .join(UseCase, UseCase.id == DataUseContract.use_case_id)
        .join(DataProduct, DataProduct.id == DataUseContractDataProduct.data_product_id)
    )
    if product_id is not None:
        statement = statement.where(
            DataUseContractDataProduct.data_product_id == product_id
        )
    return statement


def _contract_consumers_query(product_id: int, effective_date: date):
    """Collapse repeat contracts to one Use Case while retaining qualifying coverage."""
    contracts = _contract_query(product_id, effective_date).subquery()
    return (
        select(
            contracts.c.use_case_id,
            contracts.c.use_case_name,
            contracts.c.use_case_status,
            contracts.c.use_case_domain_id,
            contracts.c.product_domain_id,
            # One qualifying contract is enough for the Use Case to count as a current consumer.
            func.bool_or(contracts.c.qualifies, type_=Boolean).label("qualifies"),
        )
        .group_by(
            contracts.c.use_case_id,
            contracts.c.use_case_name,
            contracts.c.use_case_status,
            contracts.c.use_case_domain_id,
            contracts.c.product_domain_id,
        )
        .order_by(contracts.c.use_case_id)
    )


def _contract_reason(row, effective_date: date) -> str | None:
    if row.approval_status != "approved":
        return "product_association_not_approved"
    if row.contract_status not in {"approved", "implemented"}:
        return "contract_not_approved_or_implemented"
    if row.start_date > effective_date:
        return "contract_not_yet_effective"
    if row.end_date is not None and row.end_date < effective_date:
        return "contract_expired"
    if row.use_case_status != "active":
        return "use_case_not_active"
    return None


def _product_contract_evidence(
    db: Session, product_id: int, offset: int, limit: int, effective_date: date
):
    base = _contract_query(product_id, effective_date).subquery()
    qualifying_count = int(
        db.scalar(
            select(func.count(func.distinct(base.c.use_case_id))).where(
                base.c.qualifies.is_(True)
            )
        )
        or 0
    )
    query = select(base).order_by(base.c.association_id)

    def item(row):
        reason = _contract_reason(row, effective_date)
        return AnalysisEvidence(
            kind="contract_product_association",
            evidence_id=row.association_id,
            summary=f"Contract {row.contract_id} for Use Case {row.use_case_id}: {row.use_case_name}",
            qualifies=reason is None,
            reason_code=reason or "current_contractual_consumer",
            details={
                "contract_id": row.contract_id,
                "contract_status": str(row.contract_status),
                "association_id": row.association_id,
                "product_approval_status": str(row.approval_status),
                "approved_or_rejected_at": row.approved_or_rejected_at.isoformat()
                if row.approved_or_rejected_at
                else None,
                "start_date": row.start_date.isoformat(),
                "end_date": row.end_date.isoformat() if row.end_date else None,
                "use_case_id": row.use_case_id,
                "use_case_status": str(row.use_case_status),
                "use_case_domain_id": row.use_case_domain_id,
                "cross_domain": row.use_case_domain_id != row.product_domain_id,
            },
        )

    items, pagination = _paginate(db, query, offset, limit, item)
    discovery_count = int(
        db.scalar(
            select(func.count())
            .select_from(DataProductUseCase)
            .where(DataProductUseCase.data_product_id == product_id)
        )
        or 0
    )
    return items, pagination, qualifying_count, discovery_count


def _discovery_link_evidence(db: Session, product_id: int, offset: int, limit: int):
    """Keep non-contractual Product–Use Case links visible but explicitly unqualified."""
    query = (
        select(
            DataProductUseCase.id,
            UseCase.id.label("use_case_id"),
            UseCase.name,
            UseCase.status,
            UseCase.domain_id,
        )
        .join(UseCase, UseCase.id == DataProductUseCase.use_case_id)
        .where(DataProductUseCase.data_product_id == product_id)
    )
    return _paginate(
        db,
        query,
        offset,
        limit,
        lambda row: AnalysisEvidence(
            kind="discovery_use_case_link",
            evidence_id=row.id,
            summary=f"Discovery link to Use Case {row.use_case_id}: {row.name}",
            qualifies=False,
            reason_code="discovery_link_not_contractual",
            details={
                "association_id": row.id,
                "use_case_id": row.use_case_id,
                "use_case_status": str(row.status),
                "use_case_domain_id": row.domain_id,
                "contractual_coverage": False,
            },
        ),
    )


def _term_evidence(db: Session, product_id: int, offset: int, limit: int):
    qualifies = business_term_link_qualifies()
    query = (
        select(
            DataProductBusinessTerm.id.label("association_id"),
            DataProductBusinessTerm.business_term_id,
            DataProductBusinessTerm.state,
            DataProductBusinessTerm.pending_retirement,
            BusinessTerm.name,
            BusinessTerm.current,
            BusinessTerm.archived,
            BusinessTerm.published_revision_id,
            qualifies.label("qualifies"),
        )
        .join(BusinessTerm, BusinessTerm.id == DataProductBusinessTerm.business_term_id)
        .where(DataProductBusinessTerm.data_product_id == product_id)
        .order_by(DataProductBusinessTerm.id)
    )

    def item(row):
        if row.state != "published":
            reason = "association_not_published"
        elif not row.current:
            reason = "term_not_current"
        elif row.archived:
            reason = "term_archived"
        elif row.published_revision_id is None:
            reason = "term_not_published"
        else:
            reason = "effective_direct_business_term"
        return AnalysisEvidence(
            kind="direct_business_term_association",
            evidence_id=row.association_id,
            summary=row.name,
            qualifies=bool(row.qualifies),
            reason_code=reason,
            details={
                "association_id": row.association_id,
                "business_term_id": row.business_term_id,
                "state": str(row.state),
                "pending_retirement": bool(row.pending_retirement),
                "current": bool(row.current),
                "archived": bool(row.archived),
                "has_published_revision": row.published_revision_id is not None,
            },
        )

    return _paginate(db, query, offset, limit, item)


def _ownership_evidence(db: Session, asset: Asset, offset: int, limit: int):
    try:
        ownership = resolve_ownership(asset, db)
    except RuntimeError:
        raise HTTPException(
            503, "Data Owner completeness could not be evaluated safely"
        ) from None
    assignments = ownership.conflicts or (
        [ownership.effective] if ownership.effective else []
    )
    assignment_paths = _assignment_paths(
        db,
        asset.id,
        {
            assignment.asset_id
            for assignment in assignments
            if assignment.asset_id is not None
        },
    )
    # Qualification uses current enabled identities while retaining every recorded assignment.
    disabled_owners = set(
        db.scalars(
            select(User.id).where(
                User.id.in_([assignment.owner.id for assignment in assignments]),
                User.is_disabled.is_(True),
            )
        )
    )
    direct = asset.data_owner_id is not None
    items = []
    for assignment in assignments:
        items.append(
            AnalysisEvidence(
                kind="owner_assignment",
                evidence_id=assignment.asset_id,
                summary=f"Data Owner assigned on Asset {assignment.asset_id}",
                qualifies=ownership.effective is not None
                and assignment.owner.id not in disabled_owners,
                reason_code="direct_assignment"
                if direct and assignment.asset_id == asset.id
                else (
                    "nearest_inherited_assignment"
                    if ownership.effective
                    else "conflicting_nearest_assignments"
                ),
                details={
                    "source_asset_id": assignment.asset_id,
                    "source_asset_name": assignment.asset_name,
                    "owner_id": assignment.owner.id,
                    "owner_name": " ".join(
                        part
                        for part in (
                            assignment.owner.firstname.strip(),
                            assignment.owner.lastname.strip(),
                        )
                        if part
                    )
                    or assignment.owner.username,
                    "owner_since": assignment.owner_since.isoformat(),
                    "direct": assignment.asset_id == asset.id,
                    "disabled_owner_remains_valid": False,
                    "owner_is_disabled": assignment.owner.id in disabled_owners,
                    "inheritance_path": assignment_paths.get(
                        assignment.asset_id or asset.id, ""
                    ),
                },
            )
        )
    total = len(items)
    page = items[offset : offset + limit]
    pagination = EvidencePagination(
        offset=offset,
        limit=limit,
        returned=len(page),
        total=total,
        has_more=offset + len(page) < total,
        complete=offset == 0 and offset + len(page) >= total,
    )
    return page, pagination, ownership


def _assignment_paths(
    db: Session, asset_id: int, assignment_asset_ids: set[int]
) -> dict[int, str]:
    """Return one deterministic shortest containment path to each nearest assignment."""
    if not assignment_asset_ids:
        return {}
    found: dict[int, list[int]] = {}
    frontier = {asset_id: [asset_id]}
    visited = {asset_id}
    while frontier and assignment_asset_ids - found.keys():
        assigned = assignment_asset_ids.intersection(frontier)
        found.update({identity: frontier[identity] for identity in assigned})
        if assignment_asset_ids <= found.keys():
            break
        rows = db.execute(
            select(
                AssetRelationship.target_asset_id.label("child_id"),
                Asset.id.label("parent_id"),
                Asset.data_owner_id,
            )
            .join(AssetRelationship, AssetRelationship.source_asset_id == Asset.id)
            .join(AssetRelationshipType)
            .where(
                AssetRelationship.target_asset_id.in_(frontier),
                AssetRelationshipType.code == "contains",
                Asset.id.not_in(visited),
            )
            .order_by(Asset.id, AssetRelationship.target_asset_id)
        ).all()
        next_frontier: dict[int, list[int]] = {}
        for row in rows:
            path = [*frontier[row.child_id], row.parent_id]
            if row.parent_id not in next_frontier:
                next_frontier[row.parent_id] = path
            visited.add(row.parent_id)
            if row.data_owner_id is not None:
                found[row.parent_id] = path
        frontier = {
            identity: path
            for identity, path in next_frontier.items()
            if identity not in found
        }
    if assignment_asset_ids - found.keys():
        raise HTTPException(
            503, "Data Owner inheritance paths could not be resolved safely"
        )
    return {
        identity: " -> ".join(map(str, found[identity]))
        for identity in assignment_asset_ids
    }


def _scope_context(row, db: Session):
    return _applied_scope(db, row)


def explain_record(
    db: Session,
    actor: Principal,
    kpi_key: str,
    entity_id: int,
    *,
    offset: int = 0,
    limit: int = 25,
) -> RecordExplanation:
    """Evaluate one record with the exact overview population and numerator predicates."""
    service.authorize_evaluation(actor)
    definition = DEFINITIONS_BY_KEY.get(kpi_key)
    if definition is None:
        raise HTTPException(404, "Data Management Maturity KPI not found")
    entity_type = _KPI_ENTITY_TYPES[definition.key]
    _validate_page(offset, limit)
    service.establish_snapshot(db)
    started = datetime.now(UTC)
    effective_date = started.date()
    row = _entity_summary(db, entity_type, entity_id)
    entity = _summary(row, entity_type)
    applied_scope = _scope_context(row, db)
    population = record_population(definition.key, effective_date)
    selected_columns = [population.c.numerator]
    owner_metric = definition.key == "data_assets_without_effective_data_owner"
    if owner_metric:
        selected_columns.append(population.c.owner_integrity_error)
    try:
        evaluated = db.execute(
            select(*selected_columns).where(population.c.entity_id == entity_id)
        ).first()
    except DBAPIError:
        if not owner_metric:
            raise
        logger.exception(
            "Data Management Maturity ownership explanation failed during Asset traversal"
        )
        raise HTTPException(
            503, "Data Owner completeness could not be evaluated safely"
        ) from None
    if owner_metric and evaluated is not None and bool(evaluated.owner_integrity_error):
        logger.error(
            "Data Management Maturity found an invalid Asset owner assignment in an explanation"
        )
        raise HTTPException(
            503, "Data Owner completeness could not be evaluated safely"
        )
    eligible = evaluated is not None
    matches = bool(evaluated.numerator) if evaluated is not None else False
    reasons: list[ExplanationReason] = []
    evidence: list[AnalysisEvidence] = []
    discovery_links: list[AnalysisEvidence] = []
    discovery_links_pagination: EvidencePagination | None = None
    evidence_page = EvidencePagination(
        offset=offset, limit=limit, returned=0, total=0, has_more=False, complete=True
    )
    caveats: list[str] = []
    if not eligible:
        exclusion_code = {
            "use_cases_without_meaningful_business_value": "use_case_not_active",
            "data_products_without_consuming_use_cases": "data_product_not_published",
            "data_products_without_business_terms": "data_product_not_published",
            "data_assets_without_description": "asset_archived",
            "data_assets_without_effective_data_owner": "asset_archived",
            "approved_cdes": "cde_designation_status_ineligible",
        }[definition.key]
        reasons.append(
            _reason(
                exclusion_code,
                f"Record status {row.status!s} is outside this KPI's eligible population.",
            )
        )
        if definition.key == "approved_cdes":
            cde_state = db.execute(
                select(
                    CriticalDataElement.status,
                    BusinessTerm.current,
                    BusinessTerm.archived,
                )
                .join(
                    BusinessTerm,
                    BusinessTerm.id == CriticalDataElement.business_term_id,
                )
                .where(CriticalDataElement.id == entity_id)
            ).one()
            if str(cde_state.status) not in {"PROPOSED", "APPROVED"}:
                reasons.append(
                    _reason(
                        "cde_designation_status_ineligible",
                        "Only proposed or approved designations are in the denominator.",
                    )
                )
            if not cde_state.current:
                reasons.append(
                    _reason(
                        "business_term_not_current",
                        "The linked Business Term is not current.",
                    )
                )
            if cde_state.archived:
                reasons.append(
                    _reason(
                        "business_term_archived",
                        "The linked Business Term is archived.",
                    )
                )
        caveats.append(
            "Eligibility uses the same current-state population predicate as the overview and records endpoint."
        )
    elif matches:
        code_by_kpi = {
            "use_cases_without_meaningful_business_value": "no_meaningful_business_value",
            "data_products_without_consuming_use_cases": "no_current_contracted_consumer",
            "data_assets_without_description": "description_missing",
            "data_assets_without_effective_data_owner": "no_effective_data_owner",
            "data_products_without_business_terms": "no_effective_business_term",
            "approved_cdes": "designation_approved",
        }
        reasons.append(
            _reason(
                code_by_kpi[definition.key],
                "The record matches this KPI's numerator predicate.",
            )
        )
    else:
        reasons.append(
            _reason(
                "satisfies_kpi", "The eligible record does not match the KPI numerator."
            )
        )

    if definition.key == "use_cases_without_meaningful_business_value":
        evidence, evidence_page = _business_value_evidence(db, entity_id, offset, limit)
        if eligible and not evidence_page.total:
            reasons.append(
                _reason(
                    "no_business_values",
                    "No Business Value is linked to this Use Case.",
                )
            )
        elif eligible and matches:
            reasons.append(
                _reason(
                    "no_meaningful_business_values",
                    "No linked Business Value meets the deterministic completeness policy.",
                )
            )
        caveats.append(
            "Meaningfulness is deterministic structural completeness and is not financial verification."
        )
    elif definition.key == "data_products_without_consuming_use_cases":
        evidence, evidence_page, consumer_count, discovery_count = (
            _product_contract_evidence(db, entity_id, offset, limit, effective_date)
        )
        discovery_links, discovery_links_pagination = _discovery_link_evidence(
            db, entity_id, offset, limit
        )
        if eligible and consumer_count:
            reasons.append(
                _reason(
                    "has_current_contracted_consumers",
                    "At least one active Use Case has qualifying current contractual coverage.",
                )
            )
        if discovery_count:
            caveats.append(
                f"{discovery_count} discovery-only Product–Use Case links do not establish contractual coverage."
            )
        caveats.append(
            f"Distinct qualifying contracted Use Case count: {consumer_count}."
        )
        caveats.append("Contract coverage is not evidence of observed runtime usage.")
    elif definition.key == "data_products_without_business_terms":
        evidence, evidence_page = _term_evidence(db, entity_id, offset, limit)
        caveats.append(
            "Only direct published Product–Term associations count; pending retirement remains effective until publication retires the link."
        )
    elif definition.key == "data_assets_without_description":
        description_state = db.scalar(
            select(
                case(
                    (Asset.description.is_(None), literal("null")),
                    (
                        Asset.description.collate("C").regexp_match(r"^[[:space:]]*$"),
                        literal("empty_or_whitespace"),
                    ),
                    else_=literal("present"),
                )
            ).where(Asset.id == entity_id)
        )
        blank = bool(evaluated.numerator) if evaluated is not None else False
        evidence = [
            AnalysisEvidence(
                kind="asset_description",
                summary="Stored Asset description",
                qualifies=not blank,
                reason_code="description_blank" if blank else "description_present",
                details={"state": description_state},
            )
        ]
        evidence_page = EvidencePagination(
            offset=offset,
            limit=limit,
            returned=len(evidence) if offset == 0 else 0,
            total=len(evidence),
            has_more=False,
            complete=offset == 0,
        )
        reasons.append(
            _reason(
                "description_presence_only",
                "Description KPI preserves presence-only semantics; description quality is not assessed.",
            )
        )
        caveats.append("The stored description content is intentionally omitted.")
    elif definition.key == "data_assets_without_effective_data_owner":
        asset = db.get(Asset, entity_id)
        if asset is None:
            raise HTTPException(404, "Governance record not found")
        evidence, evidence_page, ownership = _ownership_evidence(
            db, asset, offset, limit
        )
        if ownership.conflicts:
            reasons.append(
                _reason(
                    "conflicting_nearest_assignments",
                    "Different owners are assigned at the nearest containing-ancestor level.",
                )
            )
        elif ownership.effective and db.scalar(
            select(User.is_disabled).where(User.id == ownership.effective.owner.id)
        ):
            # Keep recorded accountability visible without claiming that a disabled person is effective.
            reasons.append(
                _reason(
                    "disabled_owner_assignment",
                    "The nearest recorded Data Owner is disabled and cannot be effective.",
                )
            )
        elif ownership.effective:
            reasons.append(
                _reason(
                    "effective_owner_resolved",
                    "A direct or nearest inherited owner resolves the Asset.",
                )
            )
        else:
            reasons.append(
                _reason(
                    "no_owner_assignment",
                    "No direct or inherited Data Owner assignment exists.",
                )
            )
        caveats.append(
            "Ownership follows the authoritative nearest-containing-ancestor resolver; no Source System or Data Domain fallback applies."
        )
        caveats.append(
            "One deterministic shortest containment path is shown per nearest owner assignment."
        )
    else:
        cde = db.execute(
            select(
                CriticalDataElement.status,
                CriticalDataElement.data_domain_id,
                CriticalDataElement.approved_by,
                CriticalDataElement.approved_at,
                CriticalDataElement.business_term_id,
                BusinessTerm.current,
                BusinessTerm.archived,
                BusinessTerm.published_revision_id,
            )
            .join(BusinessTerm, BusinessTerm.id == CriticalDataElement.business_term_id)
            .where(CriticalDataElement.id == entity_id)
        ).one()
        qualifies = eligible and str(cde.status) == "APPROVED"
        evidence = [
            AnalysisEvidence(
                kind="cde_designation",
                evidence_id=entity_id,
                summary=f"{cde.status} CDE designation for Business Term {cde.business_term_id}",
                qualifies=qualifies,
                reason_code="designation_approved"
                if qualifies
                else "designation_not_approved_or_term_ineligible",
                details={
                    "designation_id": entity_id,
                    "status": str(cde.status),
                    "scope": "ENTERPRISE" if cde.data_domain_id is None else "DOMAIN",
                    "data_domain_id": cde.data_domain_id,
                    "approved_by": cde.approved_by,
                    "approved_at": cde.approved_at.isoformat()
                    if cde.approved_at
                    else None,
                    "business_term_id": cde.business_term_id,
                    "term_current": bool(cde.current),
                    "term_archived": bool(cde.archived),
                    "term_has_published_revision": cde.published_revision_id
                    is not None,
                },
            )
        ]
        evidence_page = EvidencePagination(
            offset=offset,
            limit=limit,
            returned=1 if offset == 0 else 0,
            total=1,
            has_more=False,
            complete=offset == 0,
        )
        reasons.append(
            _reason(
                "approval_is_not_publication",
                "CDE approval is an independent designation lifecycle and does not imply Business Term publication.",
            )
        )
        caveats.append(
            "Approved designation counts are by designation ID, not distinct Business Term."
        )

    return RecordExplanation(
        definition=definition,
        entity=entity,
        authorization_scope="enterprise",
        applied_scope=applied_scope,
        evaluation=_evaluation(started, effective_date),
        eligible=eligible,
        matches_numerator=matches,
        reasons=reasons,
        evidence=evidence[offset : offset + limit]
        if definition.key in {"data_assets_without_description", "approved_cdes"}
        else evidence,
        evidence_pagination=evidence_page,
        discovery_links=discovery_links,
        discovery_links_pagination=discovery_links_pagination,
        caveats=caveats,
    )


def _validate_sections(
    entity_type: GovernanceEntityType,
    sections: Sequence[ContextSectionName] | None,
) -> tuple[ContextSectionName, ...]:
    allowed = _CONTEXT_SECTIONS[entity_type]
    requested = tuple(dict.fromkeys(sections or ()))
    if not requested:
        return ()
    if set(requested) - set(allowed):
        raise HTTPException(
            422, "One or more context sections are unsupported for this entity type"
        )
    return requested


def get_governance_context(
    db: Session,
    actor: Principal,
    entity_type: GovernanceEntityType,
    entity_id: int,
    *,
    sections: Sequence[ContextSectionName] | None = None,
    offset: int = 0,
    limit: int = 25,
) -> GovernanceContext:
    """Return only explicitly selected governance sections with bounded evidence."""
    service.authorize_evaluation(actor)
    if entity_type not in _ENTITY_MODELS:
        raise HTTPException(422, "Unsupported governance entity type")
    _validate_page(offset, limit)
    requested = _validate_sections(entity_type, sections)
    service.establish_snapshot(db)
    started = datetime.now(UTC)
    effective_date = started.date()
    row = _entity_summary(db, entity_type, entity_id)
    output: list[ContextSection] = []
    for section in requested:
        items, pagination = _context_section(
            db, entity_type, section, entity_id, offset, limit, effective_date
        )
        output.append(ContextSection(name=section, items=items, pagination=pagination))
    return GovernanceContext(
        entity=_summary(row, entity_type),
        authorization_scope="enterprise",
        applied_scope=_applied_scope(db, row),
        evaluation=_evaluation(started, effective_date),
        sections=output,
    )


def _context_section(
    db: Session,
    entity_type: GovernanceEntityType,
    section: ContextSectionName,
    entity_id: int,
    offset: int,
    limit: int,
    effective_date: date,
):
    """Dispatch the finite governance-section allowlist to scalar SQL projections."""
    if section == "business_values":
        return _business_value_evidence(db, entity_id, offset, limit)
    if section == "data_use_contracts" and entity_type == "data_product":
        items, pagination, _count, _discovery = _product_contract_evidence(
            db, entity_id, offset, limit, effective_date
        )
        return items, pagination
    if section == "consuming_use_cases":
        query = _contract_consumers_query(entity_id, effective_date)
        return _paginate(
            db,
            query,
            offset,
            limit,
            lambda row: AnalysisEvidence(
                kind="contracted_use_case",
                evidence_id=row.use_case_id,
                summary=row.use_case_name,
                qualifies=bool(row.qualifies),
                reason_code="current_contractual_consumer"
                if row.qualifies
                else "contract_does_not_qualify",
                details={
                    "status": str(row.use_case_status),
                    "domain_id": row.use_case_domain_id,
                    "cross_domain": row.use_case_domain_id != row.product_domain_id,
                    "cross_domain_included": True,
                },
            ),
        )
    if section == "discovery_use_cases":
        return _discovery_link_evidence(db, entity_id, offset, limit)
    if section == "business_terms" and entity_type == "data_product":
        return _term_evidence(db, entity_id, offset, limit)
    if section == "assets" and entity_type == "data_product":
        query = (
            select(
                Asset.id,
                func.coalesce(Asset.display_name, Asset.name).label("name"),
                Asset.status,
            )
            .join(DataProductAsset, DataProductAsset.asset_id == Asset.id)
            .where(DataProductAsset.data_product_id == entity_id)
            .order_by(Asset.id)
        )
        return _paginate(
            db,
            query,
            offset,
            limit,
            lambda row: AnalysisEvidence(
                kind="linked_asset",
                evidence_id=row.id,
                summary=row.name,
                details={"status": str(row.status)},
            ),
        )
    if section == "data_use_contracts" and entity_type == "use_case":
        query = (
            select(
                DataUseContract.id,
                DataUseContract.status,
                DataUseContract.start_date,
                DataUseContract.end_date,
            )
            .where(DataUseContract.use_case_id == entity_id)
            .order_by(DataUseContract.id)
        )
        return _paginate(
            db,
            query,
            offset,
            limit,
            lambda row: AnalysisEvidence(
                kind="data_use_contract",
                evidence_id=row.id,
                summary=f"Contract {row.id}",
                details={
                    "status": str(row.status),
                    "start_date": row.start_date.isoformat(),
                    "end_date": row.end_date.isoformat() if row.end_date else None,
                },
            ),
        )
    if section == "source_system":
        query = (
            select(
                SourceSystem.id,
                SourceSystem.name,
                SourceSystem.source_type,
                SourceSystem.is_active,
            )
            .join(Asset, Asset.source_system_id == SourceSystem.id)
            .where(Asset.id == entity_id)
            .order_by(SourceSystem.id)
        )
        return _paginate(
            db,
            query,
            offset,
            limit,
            lambda row: AnalysisEvidence(
                kind="source_system",
                evidence_id=row.id,
                summary=row.name,
                details={
                    "source_type": row.source_type,
                    "is_active": bool(row.is_active),
                },
            ),
        )
    if section == "attribution":
        row = _entity_summary(db, entity_type, entity_id)
        item = AnalysisEvidence(
            kind="attribution",
            summary=str(row.bucket),
            details={"bucket": row.bucket, "domain_id": row.domain_id},
        )
        return [item], EvidencePagination(
            offset=offset,
            limit=limit,
            returned=1,
            total=1,
            has_more=False,
            complete=offset == 0,
        )
    if section == "ownership":
        asset = db.get(Asset, entity_id)
        if asset is None:
            raise HTTPException(404, "Governance record not found")
        return _ownership_evidence(db, asset, offset, limit)[:2]
    if section == "containment":
        query = (
            select(
                Asset.id, func.coalesce(Asset.display_name, Asset.name).label("name")
            )
            .join(AssetRelationship, AssetRelationship.source_asset_id == Asset.id)
            .join(AssetRelationshipType)
            .where(
                AssetRelationship.target_asset_id == entity_id,
                AssetRelationshipType.code == "contains",
            )
            .distinct()
            .order_by(Asset.id)
        )
        return _paginate(
            db,
            query,
            offset,
            limit,
            lambda row: AnalysisEvidence(
                kind="containing_asset",
                evidence_id=row.id,
                summary=row.name,
                details={},
            ),
        )
    if entity_type == "critical_data_element" and section in {
        "business_terms",
        "designation",
        "approval",
    }:
        query = (
            select(
                CriticalDataElement.id,
                CriticalDataElement.status,
                CriticalDataElement.data_domain_id,
                CriticalDataElement.approved_by,
                CriticalDataElement.approved_at,
                CriticalDataElement.business_term_id,
                BusinessTerm.name,
                BusinessTerm.current,
                BusinessTerm.archived,
                BusinessTerm.published_revision_id,
            )
            .join(BusinessTerm, BusinessTerm.id == CriticalDataElement.business_term_id)
            .where(CriticalDataElement.id == entity_id)
        )
        return _paginate(
            db,
            query,
            offset,
            limit,
            lambda row: AnalysisEvidence(
                kind=section,
                evidence_id=row.id,
                summary=row.name,
                qualifies=section == "designation" and str(row.status) == "APPROVED",
                reason_code="approval_does_not_imply_publication"
                if section == "approval"
                else None,
                details={
                    "business_term_id": row.business_term_id,
                    "status": str(row.status),
                    "scope": "ENTERPRISE" if row.data_domain_id is None else "DOMAIN",
                    "data_domain_id": row.data_domain_id,
                    "approved_by": row.approved_by,
                    "approved_at": row.approved_at.isoformat()
                    if row.approved_at
                    else None,
                    "term_current": bool(row.current),
                    "term_archived": bool(row.archived),
                    "term_published": row.published_revision_id is not None,
                },
            ),
        )
    raise HTTPException(422, "Context section is not supported for this entity type")
