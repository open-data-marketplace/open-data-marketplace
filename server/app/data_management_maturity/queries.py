"""Shared eligibility, attribution, and numerator queries for live measurements."""

from dataclasses import dataclass
from datetime import date

from sqlalchemy import Select, all_, case, exists, false, func, literal, or_, select
from sqlalchemy.dialects.postgresql import array
from sqlalchemy.orm import aliased
from sqlalchemy.orm.util import AliasedClass

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType
from app.business_terms.models.term import BusinessTerm
from app.business_values.model import BusinessValue
from app.critical_data_elements.model import CriticalDataElement
from app.data_products.model import DataProduct, DataProductBusinessTerm
from app.data_use_contracts.models import (
    DataUseContract,
    DataUseContractDataProduct,
)
from app.source_systems.model import SourceSystem
from app.use_cases.model import UseCase
from app.users.model import User

AssetQueryEntity = type[Asset] | AliasedClass[Asset]
SourceSystemQueryEntity = type[SourceSystem] | AliasedClass[SourceSystem]
BUCKET_DOMAIN = "domain"
BUCKET_SHARED = "enterprise_shared"
BUCKET_UNASSIGNED = "unassigned"


@dataclass(frozen=True)
class QueryScope:
    """Resolved domain and special-bucket selection shared by every KPI query."""

    domain_ids: tuple[int, ...]
    include_enterprise_shared: bool
    include_unassigned: bool


def informative_text(column):
    """Treat exact placeholders and whitespace-only content as missing narrative."""
    normalized = func.lower(
        func.regexp_replace(
            column.collate("C"), r"^[[:space:]]+|[[:space:]]+$", "", "g"
        )
    )
    return (
        column.is_not(None)
        & ~column.collate("C").regexp_match(r"^[[:space:]]*$")
        & normalized.not_in(("tbd", "todo", "n/a", "na", "unknown", "-"))
    )


def meaningful_business_value_checks():
    """Expose the exact shared completeness components for KPI and explanation."""
    informative_name = informative_text(BusinessValue.name) & (
        func.lower(
            func.regexp_replace(
                BusinessValue.name.collate("C"), r"^[[:space:]]+|[[:space:]]+$", "", "g"
            )
        )
        != "expected business value"
    )
    informative_description = informative_text(BusinessValue.description)
    informative_unit = informative_text(BusinessValue.unit)
    qualitative = (
        (BusinessValue.value_type == "QUALITATIVE")
        & BusinessValue.estimated_value.is_(None)
        & BusinessValue.unit.is_(None)
    )
    quantitative = (
        (BusinessValue.value_type == "QUANTITATIVE")
        & BusinessValue.estimated_value.is_not(None)
        & (BusinessValue.estimated_value >= 0)
        & informative_unit
    )
    measurement_shape_valid = qualitative | quantitative
    recurrence = (
        (BusinessValue.frequency == "ONE_OFF")
        & BusinessValue.recurrence_period.is_(None)
    ) | (
        (BusinessValue.frequency == "RECURRING")
        & BusinessValue.recurrence_period.is_not(None)
    )
    required = (
        BusinessValue.name.is_not(None)
        & BusinessValue.value_type.is_not(None)
        & BusinessValue.category.is_not(None)
        & BusinessValue.frequency.is_not(None)
        & BusinessValue.impact.is_not(None)
        & BusinessValue.source.is_not(None)
        & recurrence
        & (qualitative | quantitative)
    )
    return {
        "structurally_complete": required,
        "informative_name": informative_name,
        "informative_description": informative_description,
        "informative_unit": informative_unit,
        "measurement_shape_valid": measurement_shape_valid,
        "recurrence_valid": recurrence,
    }


def meaningful_business_value():
    """Keep structural benefit validity and informative narrative in one SQL predicate."""
    checks = meaningful_business_value_checks()
    return checks["structurally_complete"] & (
        checks["informative_name"] | checks["informative_description"]
    )


def use_case_query():
    """Select active Use Cases and their completeness outcome."""
    has_any_value = exists(
        select(literal(1)).where(BusinessValue.use_case_id == UseCase.id)
    )
    has_meaningful_value = exists(
        select(literal(1)).where(
            BusinessValue.use_case_id == UseCase.id, meaningful_business_value()
        )
    )
    numerator = ~has_meaningful_value
    reason_code = case(
        (~has_any_value, literal("no_business_values")),
        else_=literal("no_meaningful_business_values"),
    )
    reason = case(
        (
            ~has_any_value,
            literal("No Business Value is linked to this active Use Case."),
        ),
        else_=literal("No linked Business Value meets the completeness policy."),
    )
    return (
        select(
            UseCase.id.label("entity_id"),
            UseCase.name.label("display_name"),
            UseCase.status.label("status"),
            UseCase.domain_id.label("domain_id"),
            literal(BUCKET_DOMAIN).label("bucket"),
            numerator.label("numerator"),
            reason_code.label("reason_code"),
            reason.label("reason"),
            literal(None).label("context"),
        )
        .where(UseCase.status == "active")
        .subquery("maturity_use_cases")
    )


def qualifying_consumer_exists(effective_date: date):
    """Check current contractual approval through the actual contract association."""
    qualifies = contract_qualifies(effective_date)
    return exists(
        select(literal(1))
        .select_from(DataUseContractDataProduct)
        .join(
            DataUseContract,
            DataUseContract.id == DataUseContractDataProduct.data_use_contract_id,
        )
        .join(UseCase, UseCase.id == DataUseContract.use_case_id)
        .where(
            DataUseContractDataProduct.data_product_id == DataProduct.id,
            qualifies,
        )
    )


def contract_qualifies(effective_date: date):
    """Share current contractual coverage rules with explanations and context."""
    return (
        (DataUseContractDataProduct.approval_status == "approved")
        & DataUseContract.status.in_(("approved", "implemented"))
        & (DataUseContract.start_date <= effective_date)
        & (
            DataUseContract.end_date.is_(None)
            | (DataUseContract.end_date >= effective_date)
        )
        & (UseCase.status == "active")
    )


def business_term_link_qualifies():
    """Share direct effective Product–Term link rules with all read surfaces."""
    return (
        (DataProductBusinessTerm.state == "published")
        & BusinessTerm.current.is_(True)
        & BusinessTerm.archived.is_(False)
        & BusinessTerm.published_revision_id.is_not(None)
    )


def effective_business_term_exists():
    """Count only direct, published Product links to current readable Terms."""
    return exists(
        select(literal(1))
        .select_from(DataProductBusinessTerm)
        .join(
            BusinessTerm,
            BusinessTerm.id == DataProductBusinessTerm.business_term_id,
        )
        .where(
            DataProductBusinessTerm.data_product_id == DataProduct.id,
            business_term_link_qualifies(),
        )
    )


def products_query(effective_date: date):
    """Return one Product population with both KPI numerator flags."""
    consumers_missing = ~qualifying_consumer_exists(effective_date)
    terms_missing = ~effective_business_term_exists()
    return (
        select(
            DataProduct.id.label("entity_id"),
            DataProduct.name.label("display_name"),
            DataProduct.status.label("status"),
            DataProduct.domain_id.label("domain_id"),
            literal(BUCKET_DOMAIN).label("bucket"),
            consumers_missing.label("no_consumers"),
            terms_missing.label("no_terms"),
            case(
                (consumers_missing, literal("no_current_contracted_use_cases")),
                else_=literal(None),
            ).label("consumer_reason_code"),
            case(
                (
                    consumers_missing,
                    literal(
                        "No current qualifying approved contract covers an active Use Case."
                    ),
                ),
                else_=literal(None),
            ).label("consumer_reason"),
            case(
                (terms_missing, literal("no_effective_business_term_link")),
                else_=literal(None),
            ).label("term_reason_code"),
            case(
                (
                    terms_missing,
                    literal(
                        "No qualifying direct published Business Term link exists."
                    ),
                ),
                else_=literal(None),
            ).label("term_reason"),
            literal(None).label("context"),
        )
        .where(DataProduct.status == "published")
        .subquery("maturity_products")
    )


def _asset_scope_predicate(
    asset: AssetQueryEntity,
    source: SourceSystemQueryEntity,
    scope: QueryScope,
):
    domain_id = asset.effective_domain_id
    bucket = case(
        (asset.resolved_domain_kind == "unassigned", literal(BUCKET_UNASSIGNED)),
        (asset.resolved_domain_kind == "enterprise_shared", literal(BUCKET_SHARED)),
        else_=literal(BUCKET_DOMAIN),
    )
    filters = []
    if scope.domain_ids:
        filters.append((bucket == BUCKET_DOMAIN) & domain_id.in_(scope.domain_ids))
    if scope.include_enterprise_shared:
        filters.append(bucket == BUCKET_SHARED)
    if scope.include_unassigned:
        filters.append(bucket == BUCKET_UNASSIGNED)
    return or_(*filters) if filters else false()


def ownership_resolution_cte(
    scope: QueryScope | None = None,
    *,
    asset_ids: tuple[int, ...] | None = None,
    assignments: bool = False,
):
    """Resolve nearest containing-ancestor assignments for all eligible Assets together.

    The visited ID array prevents cycles while retaining each origin's graph paths.
    Assignments stop traversal on their path rather than truncating ownership results.
    """
    root = aliased(Asset, name="owner_root")
    root_source = aliased(SourceSystem, name="owner_root_source")
    current = aliased(Asset, name="owner_current")
    parent = aliased(Asset, name="owner_parent")
    edge = aliased(AssetRelationship, name="owner_edge")
    edge_type = aliased(AssetRelationshipType, name="owner_edge_type")
    root_paths = (
        select(
            root.id.label("asset_id"),
            root.id.label("candidate_id"),
            literal(0).label("depth"),
            array([root.id]).label("visited"),
        )
        .select_from(root)
        .outerjoin(root_source, root_source.id == root.source_system_id)
        .where(root.status.in_(("active", "deprecated", "missing")))
    )
    if scope is not None:
        root_paths = root_paths.where(_asset_scope_predicate(root, root_source, scope))
    if asset_ids is not None:
        root_paths = root_paths.where(root.id.in_(asset_ids))
    paths = root_paths.cte("maturity_owner_paths", recursive=True)
    next_path = func.array_append(paths.c.visited, parent.id)
    recursive_paths = (
        select(
            paths.c.asset_id,
            parent.id.label("candidate_id"),
            (paths.c.depth + 1).label("depth"),
            next_path.label("visited"),
        )
        .select_from(paths)
        .join(edge, edge.target_asset_id == paths.c.candidate_id)
        .join(edge_type, edge_type.id == edge.relationship_type_id)
        .join(current, current.id == paths.c.candidate_id)
        .join(parent, parent.id == edge.source_asset_id)
        .where(
            edge_type.code == "contains",
            current.data_owner_id.is_(None),
            parent.id != all_(paths.c.visited),
        )
    )
    paths = paths.union_all(recursive_paths)
    candidate = aliased(Asset, name="owner_candidate")
    owner = aliased(User, name="owner_user")
    assignment_rows = (
        select(
            paths.c.asset_id.label("asset_id"),
            paths.c.depth.label("depth"),
            candidate.id.label("source_asset_id"),
            candidate.data_owner_id.label("owner_id"),
            candidate.data_owner_since.label("owner_since"),
            owner.id.label("user_id"),
            owner.is_disabled.label("owner_disabled"),
        )
        .select_from(paths)
        .join(candidate, candidate.id == paths.c.candidate_id)
        .outerjoin(owner, owner.id == candidate.data_owner_id)
        .where(candidate.data_owner_id.is_not(None))
        .subquery("maturity_owner_assignments")
    )
    nearest_depth = (
        select(
            assignment_rows.c.asset_id,
            func.min(assignment_rows.c.depth).label("depth"),
        )
        .group_by(assignment_rows.c.asset_id)
        .subquery("maturity_nearest_owner_depth")
    )
    nearest = (
        select(
            assignment_rows.c.asset_id,
            assignment_rows.c.depth,
            assignment_rows.c.source_asset_id,
            assignment_rows.c.owner_id,
            assignment_rows.c.owner_since,
            assignment_rows.c.user_id,
            assignment_rows.c.owner_disabled,
        )
        .join(
            nearest_depth,
            (nearest_depth.c.asset_id == assignment_rows.c.asset_id)
            & (nearest_depth.c.depth == assignment_rows.c.depth),
        )
        .subquery("maturity_nearest_owners")
    )
    if assignments:
        # Responsibility batches reuse the exact nearest-owner traversal, not new inheritance rules.
        return nearest
    return (
        select(
            nearest.c.asset_id,
            # Different recorded nearest owners remain a conflict, even if one is disabled.
            # Only an agreed single enabled owner can satisfy effective ownership.
            case(
                (
                    func.count(func.distinct(nearest.c.owner_id)) > 1,
                    func.count(func.distinct(nearest.c.owner_id)),
                ),
                else_=func.count(
                    func.distinct(
                        case((nearest.c.owner_disabled.is_(False), nearest.c.owner_id))
                    )
                ),
            ).label("owner_count"),
            func.min(nearest.c.source_asset_id).label("source_asset_id"),
            func.max(
                case(
                    (
                        (nearest.c.owner_since.is_(None))
                        | (nearest.c.user_id.is_(None)),
                        1,
                    ),
                    else_=0,
                )
            ).label("integrity_error"),
        )
        .group_by(nearest.c.asset_id)
        # Compute the catalogue-wide owner aggregate once, rather than again for every joined Asset.
        .cte("maturity_resolved_ownership")
        .prefix_with("MATERIALIZED")
    )


def asset_population(include_ownership: bool = True, scope: QueryScope | None = None):
    """Share the full eligible Asset set, attribution, description, and owner outcome."""
    source_domain = Asset.effective_domain_id
    bucket = case(
        (Asset.resolved_domain_kind == "unassigned", literal(BUCKET_UNASSIGNED)),
        (Asset.resolved_domain_kind == "enterprise_shared", literal(BUCKET_SHARED)),
        else_=literal(BUCKET_DOMAIN),
    )
    owner_resolution = ownership_resolution_cte(scope) if include_ownership else None
    no_effective_owner = (
        owner_resolution.c.asset_id.is_(None) | (owner_resolution.c.owner_count != 1)
        if owner_resolution is not None
        else literal(False)
    )
    blank_description = Asset.description.is_(None) | Asset.description.collate(
        "C"
    ).regexp_match(r"^[[:space:]]*$")
    owner_reason_code = (
        case(
            (owner_resolution.c.asset_id.is_(None), literal("no_owner_assignment")),
            (owner_resolution.c.owner_count == 0, literal("disabled_owner_assignment")),
            (
                owner_resolution.c.owner_count != 1,
                literal("conflicting_inherited_owners"),
            ),
            else_=literal(None),
        )
        if owner_resolution is not None
        else literal(None)
    )
    owner_reason = (
        case(
            (
                owner_resolution.c.asset_id.is_(None),
                literal(
                    "No Data Owner assignment exists on this Asset or its ancestors."
                ),
            ),
            (
                owner_resolution.c.owner_count == 0,
                literal(
                    "The nearest recorded Data Owner is disabled and cannot be effective."
                ),
            ),
            (
                owner_resolution.c.owner_count != 1,
                literal("Nearest containing ancestors have conflicting Data Owners."),
            ),
            else_=literal(None),
        )
        if owner_resolution is not None
        else literal(None)
    )
    owner_integrity_error = (
        func.coalesce(owner_resolution.c.integrity_error, 0)
        if owner_resolution is not None
        else literal(0)
    )
    statement = (
        select(
            Asset.id.label("entity_id"),
            func.coalesce(Asset.display_name, Asset.name).label("display_name"),
            Asset.status.label("status"),
            Asset.source_system_id.label("source_system_id"),
            source_domain.label("domain_id"),
            bucket.label("bucket"),
            blank_description.label("blank_description"),
            no_effective_owner.label("no_effective_owner"),
            owner_reason_code.label("owner_reason_code"),
            owner_reason.label("owner_reason"),
            case(
                (blank_description, literal("blank_description")),
                else_=literal(None),
            ).label("description_reason_code"),
            case(
                (
                    blank_description,
                    literal("The stored Asset description is blank."),
                ),
                else_=literal(None),
            ).label("description_reason"),
            literal(None).label("context"),
            owner_integrity_error.label("owner_integrity_error"),
        )
        .select_from(Asset)
        .outerjoin(SourceSystem, SourceSystem.id == Asset.source_system_id)
        .where(Asset.status.in_(("active", "deprecated", "missing")))
    )
    if scope is not None:
        statement = statement.where(_asset_scope_predicate(Asset, SourceSystem, scope))
    if owner_resolution is not None:
        statement = statement.outerjoin(
            owner_resolution, owner_resolution.c.asset_id == Asset.id
        )
    return statement.subquery("maturity_assets")


def cde_query():
    """Select current eligible CDE designations, including enterprise scope."""
    bucket = case(
        (CriticalDataElement.data_domain_id.is_(None), literal(BUCKET_SHARED)),
        else_=literal(BUCKET_DOMAIN),
    )
    return (
        select(
            CriticalDataElement.id.label("entity_id"),
            BusinessTerm.name.label("display_name"),
            CriticalDataElement.status.label("status"),
            CriticalDataElement.data_domain_id.label("domain_id"),
            bucket.label("bucket"),
            (CriticalDataElement.status == "APPROVED").label("numerator"),
            case(
                (CriticalDataElement.status == "APPROVED", literal("approved")),
                else_=literal(None),
            ).label("reason_code"),
            case(
                (
                    CriticalDataElement.status == "APPROVED",
                    literal("This CDE designation is approved."),
                ),
                else_=literal(None),
            ).label("reason"),
            literal(None).label("context"),
        )
        .join(BusinessTerm, BusinessTerm.id == CriticalDataElement.business_term_id)
        .where(
            CriticalDataElement.status.in_(("PROPOSED", "APPROVED")),
            BusinessTerm.current.is_(True),
            BusinessTerm.archived.is_(False),
        )
        .subquery("maturity_cdes")
    )


def record_population(
    kpi_key: str, effective_date: date, scope: QueryScope | None = None
):
    """Normalize each explicit KPI evaluator to one bounded drill-down contract."""
    if kpi_key == "use_cases_without_meaningful_business_value":
        return use_case_query()
    if kpi_key == "data_products_without_consuming_use_cases":
        products = products_query(effective_date)
        return select(
            products.c.entity_id,
            products.c.display_name,
            products.c.status,
            products.c.domain_id,
            products.c.bucket,
            products.c.no_consumers.label("numerator"),
            products.c.consumer_reason_code.label("reason_code"),
            products.c.consumer_reason.label("reason"),
            products.c.context,
        ).subquery("maturity_product_consumer_records")
    if kpi_key == "data_products_without_business_terms":
        products = products_query(effective_date)
        return select(
            products.c.entity_id,
            products.c.display_name,
            products.c.status,
            products.c.domain_id,
            products.c.bucket,
            products.c.no_terms.label("numerator"),
            products.c.term_reason_code.label("reason_code"),
            products.c.term_reason.label("reason"),
            products.c.context,
        ).subquery("maturity_product_term_records")
    if kpi_key == "data_assets_without_description":
        assets = asset_population(include_ownership=False, scope=scope)
        return select(
            assets.c.entity_id,
            assets.c.display_name,
            assets.c.status,
            assets.c.domain_id,
            assets.c.bucket,
            assets.c.blank_description.label("numerator"),
            assets.c.description_reason_code.label("reason_code"),
            assets.c.description_reason.label("reason"),
            assets.c.context,
            assets.c.owner_integrity_error,
        ).subquery("maturity_asset_description_records")
    if kpi_key == "data_assets_without_effective_data_owner":
        assets = asset_population(scope=scope)
        return select(
            assets.c.entity_id,
            assets.c.display_name,
            assets.c.status,
            assets.c.domain_id,
            assets.c.bucket,
            assets.c.no_effective_owner.label("numerator"),
            assets.c.owner_reason_code.label("reason_code"),
            assets.c.owner_reason.label("reason"),
            assets.c.context,
            assets.c.owner_integrity_error,
        ).subquery("maturity_asset_owner_records")
    if kpi_key == "approved_cdes":
        return cde_query()
    raise ValueError(f"No Data Management Maturity evaluator for KPI {kpi_key!r}")


def apply_scope(statement: Select, entity, scope: QueryScope) -> Select:
    """Apply the resolved disjoint row selection before counting or pagination."""
    filters = []
    if scope.domain_ids:
        filters.append(
            (entity.c.bucket == BUCKET_DOMAIN)
            & entity.c.domain_id.in_(scope.domain_ids)
        )
    if scope.include_enterprise_shared:
        filters.append(entity.c.bucket == BUCKET_SHARED)
    if scope.include_unassigned:
        filters.append(entity.c.bucket == BUCKET_UNASSIGNED)
    return statement.where(or_(*filters) if filters else false())


def ownership_integrity_count(db, scoped_assets, scope: QueryScope) -> int:
    """Return reachable nearest assignments with missing owners or timestamps."""
    filtered = apply_scope(select(*scoped_assets.c), scoped_assets, scope).subquery()
    return int(
        db.scalar(select(func.coalesce(func.sum(filtered.c.owner_integrity_error), 0)))
        or 0
    )


def grouped_counts(db, query, scope: QueryScope, group_columns: tuple[str, ...]):
    """Aggregate a population by direct attribution and selected numerator flags."""
    filtered = apply_scope(select(*query.c), query, scope).subquery()
    groups = tuple(filtered.c[name] for name in group_columns)
    return db.execute(
        select(
            filtered.c.domain_id,
            filtered.c.bucket,
            *groups,
            func.count().label("row_count"),
        ).group_by(
            filtered.c.domain_id,
            filtered.c.bucket,
            *groups,
        )
    ).all()
