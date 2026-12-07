"""Database-side version selection and bulk direct-relationship projections."""

from sqlalchemy import Select, case, func, or_, select
from sqlalchemy.orm import Session, defer, joinedload

from app.assets.model import Asset
from app.business_rules.model import (
    BusinessRule,
    BusinessRuleDataQualityCheck,
    BusinessRuleLogicalAttribute,
    BusinessRuleLogicalEntity,
)
from app.business_rules.schemas import (
    BusinessRuleDataQualityCheckSummary,
    BusinessRuleFilters,
    BusinessRuleLogicalAttributeSummary,
    BusinessRuleLogicalEntitySummary,
    BusinessRuleLookupItem,
    BusinessRuleLookupPage,
    BusinessRuleSummary,
)
from app.core.database.expressions import catalogue_text
from app.data_quality.model import DataQualityCheck
from app.logical_data_models.model import (
    LogicalAttribute,
    LogicalDataModel,
    LogicalEntity,
)
from app.source_systems.model import SourceSystem

# Collection names are API commands, not relationship backrefs on historical rows.
LINK_MODELS = {
    "logical_entity_ids": (BusinessRuleLogicalEntity, "logical_entity_id"),
    "logical_attribute_ids": (BusinessRuleLogicalAttribute, "logical_attribute_id"),
    "data_quality_check_ids": (BusinessRuleDataQualityCheck, "data_quality_check_id"),
}


def visible_links(model):
    """Logical browse visibility also governs counts and presence; Checks are shared catalogue reads."""
    statement = select(model.id).where(model.business_rule_id == BusinessRule.id)
    if model is BusinessRuleLogicalEntity:
        statement = statement.join(
            LogicalEntity, LogicalEntity.id == model.logical_entity_id
        ).join(
            LogicalDataModel, LogicalDataModel.id == LogicalEntity.logical_data_model_id
        )
        statement = statement.where(
            LogicalEntity.status == "published", LogicalDataModel.status == "published"
        )
    elif model is BusinessRuleLogicalAttribute:
        statement = (
            statement.join(
                LogicalAttribute, LogicalAttribute.id == model.logical_attribute_id
            )
            .join(LogicalEntity, LogicalEntity.id == LogicalAttribute.logical_entity_id)
            .join(
                LogicalDataModel,
                LogicalDataModel.id == LogicalEntity.logical_data_model_id,
            )
        )
        statement = statement.where(
            LogicalAttribute.status == "published",
            LogicalEntity.status == "published",
            LogicalDataModel.status == "published",
        )
    return statement.correlate(BusinessRule)


def latest_statement(filters: BusinessRuleFilters) -> Select:
    """Select the highest functional version before applying overview filters."""
    latest = (
        select(BusinessRule.rule_key, func.max(BusinessRule.version).label("version"))
        .group_by(BusinessRule.rule_key)
        .subquery()
    )
    statement = select(BusinessRule).join(
        latest,
        (BusinessRule.rule_key == latest.c.rule_key)
        & (BusinessRule.version == latest.c.version),
    )
    if filters.search:
        statement = statement.where(
            or_(
                *(
                    column.icontains(filters.search, autoescape=True)
                    for column in (
                        BusinessRule.name,
                        BusinessRule.code,
                        BusinessRule.rule_key,
                        BusinessRule.description,
                    )
                )
            )
        )
    for field in (
        "status",
        "rule_type",
        "severity",
        "data_domain_id",
        "owner_id",
        "steward_id",
    ):
        value = getattr(filters, field)
        if value is not None:
            statement = statement.where(getattr(BusinessRule, field) == value)
    if filters.data_domain_ids:
        # Several exact Domain choices share one latest-version catalogue query.
        statement = statement.where(
            BusinessRule.data_domain_id.in_(filters.data_domain_ids)
        )
    for field, model in (
        ("has_logical_entities", BusinessRuleLogicalEntity),
        ("has_logical_attributes", BusinessRuleLogicalAttribute),
        ("has_data_quality_checks", BusinessRuleDataQualityCheck),
    ):
        value = getattr(filters, field)
        if value is not None:
            predicate = visible_links(model).exists()
            statement = statement.where(predicate if value else ~predicate)
    return statement


def check_rules(
    db: Session,
    check_id: int,
    manageable_domains: list[int],
    *,
    choices: bool,
    search: str,
    domain_id: int | None,
    offset: int,
    limit: int,
) -> tuple[list[BusinessRule], int]:
    """Historical mappings never cause an old requirement to reappear as a current link."""
    statement = latest_statement(
        BusinessRuleFilters(search=search, data_domain_id=domain_id)
    )
    linked = (
        select(BusinessRuleDataQualityCheck.id)
        .where(
            BusinessRuleDataQualityCheck.business_rule_id == BusinessRule.id,
            BusinessRuleDataQualityCheck.data_quality_check_id == check_id,
        )
        .correlate(BusinessRule)
        .exists()
    )
    if choices:
        # Only authorized, unlinked requirements can be selected for this check.
        statement = statement.where(
            ~linked, BusinessRule.data_domain_id.in_(manageable_domains)
        )
    else:
        statement = statement.where(linked)
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = list(
        db.scalars(
            statement.options(joinedload(BusinessRule.data_domain))
            .order_by(BusinessRule.name, BusinessRule.id)
            .offset(offset)
            .limit(limit)
        )
    )
    return rows, total


def _summaries():
    # Override User's default select-in responsibilities: identity summaries need no account graph.
    return (
        joinedload(BusinessRule.data_domain).raiseload("*"),
        joinedload(BusinessRule.owner).raiseload("*"),
        joinedload(BusinessRule.steward).raiseload("*"),
        joinedload(BusinessRule.created_by).raiseload("*"),
    )


def get(db: Session, identity: int, *, lock: bool = False) -> BusinessRule | None:
    statement = select(BusinessRule).where(BusinessRule.id == identity)
    if lock:
        # Lock only the addressed immutable row, not nullable joins or unrelated catalogue identities.
        statement = statement.with_for_update().execution_options(
            populate_existing=True
        )
    else:
        statement = statement.options(*_summaries())
    return db.scalar(statement)


def latest(db: Session, rule_key: str, *, lock: bool = False) -> tuple[int, int]:
    statement = (
        select(BusinessRule.id, BusinessRule.version)
        .where(BusinessRule.rule_key == rule_key)
        .order_by(BusinessRule.version.desc())
        .limit(1)
    )
    if lock:
        # A locking current read sees a successor committed while the source-row lock was awaited.
        statement = statement.with_for_update()
    row = db.execute(statement).one()
    return row[0], row[1]


def list_rules(db: Session, filters: BusinessRuleFilters):
    statement = latest_statement(filters)
    # Aggregate the complete identically filtered catalogue, independent of the requested page.
    filtered = statement.with_only_columns(
        BusinessRule.id,
        BusinessRule.data_domain_id,
        visible_links(BusinessRuleDataQualityCheck).exists().label("has_checks"),
    ).subquery()
    aggregate = (
        db.execute(
            select(
                func.count().label("rule_count"),
                func.count(func.distinct(filtered.c.data_domain_id)).label(
                    "domain_count"
                ),
                func.coalesce(
                    func.sum(case((filtered.c.has_checks, 1), else_=0)), 0
                ).label("linked_check_rule_count"),
            ).select_from(filtered)
        )
        .mappings()
        .one()
    )
    summary = BusinessRuleSummary.model_validate(aggregate)
    counts = [
        visible_links(model).with_only_columns(func.count(model.id)).scalar_subquery()
        for model, _ in LINK_MODELS.values()
    ]
    ordering = (
        case(
            {"low": 0, "medium": 1, "high": 2, "critical": 3},
            value=BusinessRule.severity,
        )
        if filters.sort_by == "severity"
        else getattr(BusinessRule, filters.sort_by)
    )
    ordering = ordering.asc() if filters.sort_direction == "asc" else ordering.desc()
    # Indexed counts are evaluated for page rows in the same SELECT, without cross-product joins.
    rows = db.execute(
        statement.add_columns(*counts)
        .options(*_summaries(), defer(BusinessRule.expression))
        .order_by(ordering, BusinessRule.id)
        .offset(filters.offset)
        .limit(filters.limit)
    ).all()
    return rows, summary.rule_count, summary


def history(db: Session, rule_key: str, offset: int, limit: int):
    predicate = BusinessRule.rule_key == rule_key
    total = db.scalar(select(func.count(BusinessRule.id)).where(predicate)) or 0
    rows = db.scalars(
        select(BusinessRule)
        .where(predicate)
        .options(*_summaries(), defer(BusinessRule.expression))
        .order_by(BusinessRule.version.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return rows, total


def deletion_history(db: Session, rule_key: str) -> list[BusinessRule]:
    """Lock the entire draft family in successor-first order before removing it."""
    return list(
        db.scalars(
            select(BusinessRule)
            .where(BusinessRule.rule_key == rule_key)
            .order_by(BusinessRule.version.desc())
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )


def delete_history(db: Session, rows: list[BusinessRule]) -> None:
    """Remove draft applicability, then successors before their restrictive predecessors."""
    identities = [row.id for row in rows]
    for model, _ in LINK_MODELS.values():
        for link in db.scalars(
            select(model).where(model.business_rule_id.in_(identities))
        ):
            db.delete(link)
    db.flush()
    for row in rows:
        db.delete(row)
        db.flush()


def link_ids(db: Session, identity: int) -> dict[str, list[int]]:
    return {
        name: list(
            db.scalars(
                select(getattr(model, column))
                .where(model.business_rule_id == identity)
                .order_by(getattr(model, column))
            )
        )
        for name, (model, column) in LINK_MODELS.items()
    }


def insert(db: Session, row: BusinessRule, links: dict[str, list[int]]) -> None:
    # Flush once for version identity; all associations remain in the coordinating transaction.
    db.add(row)
    db.flush()
    for name, identities in links.items():
        model, column = LINK_MODELS[name]
        db.add_all(
            [
                model(business_rule_id=row.id, **{column: identity})
                for identity in identities
            ]
        )
    db.flush()


def direct_relationships(db: Session, identity: int):
    entities = db.execute(
        select(
            LogicalEntity.id,
            LogicalEntity.name,
            LogicalEntity.code,
            LogicalEntity.logical_data_model_id,
            LogicalDataModel.name.label("logical_data_model_name"),
        )
        .join(
            LogicalDataModel, LogicalDataModel.id == LogicalEntity.logical_data_model_id
        )
        .join(
            BusinessRuleLogicalEntity,
            BusinessRuleLogicalEntity.logical_entity_id == LogicalEntity.id,
        )
        .where(BusinessRuleLogicalEntity.business_rule_id == identity)
        .order_by(LogicalEntity.name, LogicalEntity.id)
    ).mappings()
    attributes = db.execute(
        select(
            LogicalAttribute.id,
            LogicalAttribute.name,
            LogicalAttribute.code,
            LogicalAttribute.logical_entity_id,
            LogicalEntity.name.label("logical_entity_name"),
            LogicalDataModel.name.label("logical_data_model_name"),
        )
        .join(LogicalEntity, LogicalEntity.id == LogicalAttribute.logical_entity_id)
        .join(
            LogicalDataModel, LogicalDataModel.id == LogicalEntity.logical_data_model_id
        )
        .join(
            BusinessRuleLogicalAttribute,
            BusinessRuleLogicalAttribute.logical_attribute_id == LogicalAttribute.id,
        )
        .where(BusinessRuleLogicalAttribute.business_rule_id == identity)
        .order_by(LogicalAttribute.name, LogicalAttribute.id)
    ).mappings()
    checks = db.execute(
        select(DataQualityCheck, Asset.name, SourceSystem.name)
        .join(Asset, Asset.id == DataQualityCheck.asset_id)
        .outerjoin(SourceSystem, SourceSystem.id == Asset.source_system_id)
        .join(
            BusinessRuleDataQualityCheck,
            BusinessRuleDataQualityCheck.data_quality_check_id == DataQualityCheck.id,
        )
        .where(BusinessRuleDataQualityCheck.business_rule_id == identity)
        .order_by(DataQualityCheck.name, DataQualityCheck.id)
    )
    return (
        [BusinessRuleLogicalEntitySummary.model_validate(row) for row in entities],
        [BusinessRuleLogicalAttributeSummary.model_validate(row) for row in attributes],
        [
            BusinessRuleDataQualityCheckSummary(
                **BusinessRuleDataQualityCheckSummary.model_validate(row).model_dump(
                    exclude={"asset_name", "source_system_name"}
                ),
                asset_name=asset_name,
                source_system_name=source_name,
            )
            for row, asset_name, source_name in checks
        ],
    )


def reference_ids(db: Session, name: str, identities: list[int]) -> set[int]:
    """Bulk-validate new logical links with the published browse visibility hierarchy."""
    if not identities:
        return set()
    if name == "logical_entity_ids":
        statement = (
            select(LogicalEntity.id)
            .join(LogicalDataModel)
            .where(
                LogicalEntity.status == "published",
                LogicalDataModel.status == "published",
            )
        )
        column = LogicalEntity.id
    elif name == "logical_attribute_ids":
        statement = (
            select(LogicalAttribute.id)
            .join(LogicalEntity)
            .join(LogicalDataModel)
            .where(
                LogicalAttribute.status == "published",
                LogicalEntity.status == "published",
                LogicalDataModel.status == "published",
            )
        )
        column = LogicalAttribute.id
    else:
        # Existing DQ Check catalogue reads are shared across Assets, domains and Check statuses.
        statement = select(DataQualityCheck.id)
        column = DataQualityCheck.id
    return set(db.scalars(statement.where(column.in_(identities))))


def lookup(
    db: Session, kind: str, search: str, offset: int, limit: int
) -> BusinessRuleLookupPage:
    """Search a bounded set with model or physical Asset and Source System context."""
    if kind == "entities":
        model = LogicalEntity
        context = LogicalDataModel.name
        statement = (
            select(model.id, model.name, context.label("context"))
            .select_from(LogicalEntity)
            .join(
                LogicalDataModel,
                LogicalDataModel.id == LogicalEntity.logical_data_model_id,
            )
            .where(model.status == "published", LogicalDataModel.status == "published")
        )
    elif kind == "attributes":
        model = LogicalAttribute
        context = func.concat(LogicalDataModel.name, " · ", LogicalEntity.name)
        statement = (
            select(
                model.id,
                func.concat(LogicalEntity.name, ".", model.name).label("name"),
                context.label("context"),
            )
            .select_from(LogicalAttribute)
            .join(LogicalEntity, LogicalEntity.id == LogicalAttribute.logical_entity_id)
            .join(
                LogicalDataModel,
                LogicalDataModel.id == LogicalEntity.logical_data_model_id,
            )
            .where(
                model.status == "published",
                LogicalEntity.status == "published",
                LogicalDataModel.status == "published",
            )
        )
    else:
        model = DataQualityCheck
        context = func.concat(
            Asset.name, " · ", func.coalesce(SourceSystem.name, "No Source System")
        )
        statement = (
            select(model.id, model.name, context.label("context"))
            .select_from(DataQualityCheck)
            .join(Asset, Asset.id == DataQualityCheck.asset_id)
            .outerjoin(SourceSystem, SourceSystem.id == Asset.source_system_id)
        )
    if search:
        statement = statement.where(
            or_(
                model.name.icontains(search, autoescape=True),
                catalogue_text(context).icontains(search, autoescape=True),
            )
        )
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = db.execute(
        statement.order_by(model.name, model.id).offset(offset).limit(limit)
    ).mappings()
    return BusinessRuleLookupPage(
        items=[BusinessRuleLookupItem.model_validate(row) for row in rows],
        total=total,
        offset=offset,
        limit=limit,
    )
