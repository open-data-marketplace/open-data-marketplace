"""Efficient, authenticated browse queries for published Logical Data Models."""

from typing import Literal

from fastapi import HTTPException
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import InstrumentedAttribute
from sqlalchemy.sql.elements import ColumnElement

from app.domains.model import Domain
from app.logical_data_models.attribute_metadata import display_type
from app.logical_data_models.model import (
    LogicalAttribute,
    LogicalDataModel,
    LogicalDataType,
    LogicalEntity,
)
from app.logical_data_models.schemas import (
    LogicalAttributeBrowseItem,
    LogicalAttributeBrowsePage,
    LogicalDataModelBrowseContext,
    LogicalDataModelBrowseFilters,
    LogicalDataModelBrowseItem,
    LogicalDataModelBrowsePage,
    LogicalDataModelBrowseSummary,
    LogicalDataModelDomainOption,
    LogicalDataTypeBrowseSummary,
    LogicalEntityBrowseItem,
    LogicalEntityBrowsePage,
    LogicalEntityBrowseReference,
    LogicalIdentifierFilter,
    LogicalModelAttributeBrowseItem,
    LogicalModelAttributeBrowsePage,
)

LogicalModelSort = Literal["name"]
LogicalChildSort = Literal["ordinal", "name"]
SortDirection = Literal["asc", "desc"]
LogicalModelDomainFilter = str
LogicalModelStatusFilter = Literal["published"]
SearchColumn = InstrumentedAttribute[str] | InstrumentedAttribute[str | None]


def _attribute_item(
    attribute: LogicalAttribute,
    type_id: int | None,
    type_name: str | None,
    type_code: str | None,
) -> LogicalAttributeBrowseItem:
    # Every browse surface shares the same stored flags and canonical type display.
    return LogicalAttributeBrowseItem(
        id=attribute.id,
        logical_entity_id=attribute.logical_entity_id,
        name=attribute.name,
        code=attribute.code,
        definition=attribute.definition,
        ordinal=attribute.ordinal,
        data_type=attribute.data_type,
        display_type=display_type(
            attribute.data_type, attribute.length, attribute.precision, attribute.scale
        ),
        length=attribute.length,
        precision=attribute.precision,
        scale=attribute.scale,
        is_primary_identifier=attribute.is_primary_identifier,
        is_foreign_identifier=attribute.is_foreign_identifier,
        is_mandatory=attribute.is_mandatory,
        is_functionally_mandatory=attribute.is_functionally_mandatory,
        is_personal_data=attribute.is_personal_data,
        gdpr_rating=attribute.gdpr_rating,
        status=attribute.status,
        logical_data_type=(
            LogicalDataTypeBrowseSummary(id=type_id, name=type_name, code=type_code)
            if type_id is not None and type_name is not None and type_code is not None
            else None
        ),
    )


def _identifier_conditions(
    identifier: LogicalIdentifierFilter,
) -> list[ColumnElement[bool]]:
    # Both flags are persisted non-null booleans; primary/foreign intentionally overlap.
    match identifier:
        case LogicalIdentifierFilter.PRIMARY:
            return [LogicalAttribute.is_primary_identifier.is_(True)]
        case LogicalIdentifierFilter.FOREIGN:
            return [LogicalAttribute.is_foreign_identifier.is_(True)]
        case LogicalIdentifierFilter.BOTH:
            return [
                LogicalAttribute.is_primary_identifier.is_(True),
                LogicalAttribute.is_foreign_identifier.is_(True),
            ]
        case LogicalIdentifierFilter.NONE:
            return [
                LogicalAttribute.is_primary_identifier.is_(False),
                LogicalAttribute.is_foreign_identifier.is_(False),
            ]
        case LogicalIdentifierFilter.ALL:
            return []


def _model_attribute_ordering(entity_id: int | None):
    # Missing ordinals sort last; stable identities break ties without mixing Entities.
    attribute_order = (
        LogicalAttribute.ordinal.is_(None).asc(),
        LogicalAttribute.ordinal.asc(),
        LogicalAttribute.id.asc(),
    )
    return (
        (*_entity_ordering("ordinal", "asc"), *attribute_order)
        if entity_id is None
        else attribute_order
    )


def list_model_attributes(
    db: Session,
    model_id: int,
    *,
    search: str,
    entity_id: int | None,
    identifier: LogicalIdentifierFilter,
    offset: int,
    limit: int,
) -> LogicalModelAttributeBrowsePage:
    """Browse one published model with the same AND filters for rows and total."""
    model = _require_published_model(db, model_id)
    selected_entity = None
    if entity_id is not None:
        selected_entity = db.scalar(
            select(LogicalEntity).where(
                LogicalEntity.id == entity_id,
                LogicalEntity.logical_data_model_id == model_id,
                LogicalEntity.status == "published",
            )
        )
        if selected_entity is None:
            raise HTTPException(
                404, "Logical Entity not found in this Logical Data Model"
            )
    conditions = [
        LogicalEntity.logical_data_model_id == model_id,
        LogicalEntity.status == "published",
        LogicalAttribute.status == "published",
        *_search_conditions(
            search,
            LogicalAttribute.name,
            LogicalAttribute.code,
            LogicalAttribute.definition,
        ),
        *_identifier_conditions(identifier),
    ]
    if entity_id is not None:
        conditions.append(LogicalAttribute.logical_entity_id == entity_id)
    total = (
        db.scalar(
            select(func.count(LogicalAttribute.id))
            .join(LogicalEntity, LogicalEntity.id == LogicalAttribute.logical_entity_id)
            .where(*conditions)
        )
        or 0
    )
    rows = db.execute(
        select(
            LogicalAttribute,
            LogicalEntity,
            LogicalDataType.id,
            LogicalDataType.name,
            LogicalDataType.code,
        )
        .join(LogicalEntity, LogicalEntity.id == LogicalAttribute.logical_entity_id)
        .outerjoin(
            LogicalDataType,
            (LogicalDataType.id == LogicalAttribute.logical_data_type_id)
            & (LogicalDataType.status == "published")
            & (LogicalDataType.logical_data_model_id == model_id),
        )
        .where(*conditions)
        .order_by(*_model_attribute_ordering(entity_id))
        .offset(offset)
        .limit(limit)
    ).all()
    return LogicalModelAttributeBrowsePage(
        model=_model_context(db, model),
        selected_entity=(
            LogicalEntityBrowseReference.model_validate(selected_entity)
            if selected_entity is not None
            else None
        ),
        items=[
            LogicalModelAttributeBrowseItem.model_validate(
                {
                    **_attribute_item(
                        attribute, type_id, type_name, type_code
                    ).model_dump(),
                    "entity": LogicalEntityBrowseReference.model_validate(entity),
                }
            )
            for attribute, entity, type_id, type_name, type_code in rows
        ],
        total=int(total),
        offset=offset,
        limit=limit,
    )


def _search_conditions(
    search: str, *columns: SearchColumn
) -> list[ColumnElement[bool]]:
    term = search.strip()
    if not term:
        return []
    return [or_(*(column.icontains(term, autoescape=True) for column in columns))]


def _published_entity_counts():
    return (
        select(
            LogicalEntity.logical_data_model_id.label("model_id"),
            func.count(LogicalEntity.id).label("entity_count"),
        )
        .where(LogicalEntity.status == "published")
        .group_by(LogicalEntity.logical_data_model_id)
        .subquery()
    )


def _published_attribute_counts_by_model():
    return (
        select(
            LogicalEntity.logical_data_model_id.label("model_id"),
            func.count(LogicalAttribute.id).label("attribute_count"),
        )
        .join(
            LogicalEntity,
            LogicalEntity.id == LogicalAttribute.logical_entity_id,
        )
        .where(
            LogicalEntity.status == "published",
            LogicalAttribute.status == "published",
        )
        .group_by(LogicalEntity.logical_data_model_id)
        .subquery()
    )


def _published_attribute_counts_by_entity():
    # Count published flags independently: one Attribute can contribute to both totals.
    return (
        select(
            LogicalAttribute.logical_entity_id.label("entity_id"),
            func.count(LogicalAttribute.id).label("attribute_count"),
            func.sum(case((LogicalAttribute.is_primary_identifier, 1), else_=0)).label(
                "primary_count"
            ),
            func.sum(case((LogicalAttribute.is_foreign_identifier, 1), else_=0)).label(
                "foreign_count"
            ),
        )
        .where(LogicalAttribute.status == "published")
        .group_by(LogicalAttribute.logical_entity_id)
        .subquery()
    )


def _require_published_model(db: Session, model_id: int) -> LogicalDataModel:
    # Hidden or unpublished containers are indistinguishable from missing models to a reader.
    model = db.scalar(
        select(LogicalDataModel).where(
            LogicalDataModel.id == model_id,
            LogicalDataModel.status == "published",
        )
    )
    if model is None:
        raise HTTPException(status_code=404, detail="Logical Data Model not found")
    return model


def _model_context(
    db: Session, model: LogicalDataModel
) -> LogicalDataModelBrowseContext:
    # Header totals cover the whole published model, never the current search or page.
    entity_count = (
        select(func.count(LogicalEntity.id))
        .where(
            LogicalEntity.logical_data_model_id == model.id,
            LogicalEntity.status == "published",
        )
        .scalar_subquery()
    )
    attribute_count = (
        select(func.count(LogicalAttribute.id))
        .join(LogicalEntity, LogicalEntity.id == LogicalAttribute.logical_entity_id)
        .where(
            LogicalEntity.logical_data_model_id == model.id,
            LogicalEntity.status == "published",
            LogicalAttribute.status == "published",
        )
        .scalar_subquery()
    )
    entities, attributes = db.execute(select(entity_count, attribute_count)).one()
    return LogicalDataModelBrowseContext(
        id=model.id,
        name=model.name,
        code=model.code,
        status=model.status,
        entity_count=int(entities),
        attribute_count=int(attributes),
    )


def list_logical_data_models(
    db: Session,
    *,
    search: str,
    domain: LogicalModelDomainFilter | None,
    domains: list[str] | None = None,
    status: LogicalModelStatusFilter | None,
    sort_by: LogicalModelSort,
    sort_direction: SortDirection,
    offset: int,
    limit: int,
) -> LogicalDataModelBrowsePage:
    """Return one bounded page with counts aggregated once per SQL query."""
    conditions = [LogicalDataModel.status == "published"]
    if status is not None:
        conditions.append(LogicalDataModel.status == status)
    if domain == "unassigned":
        # Unassigned legacy models remain discoverable beside explicitly governed imports.
        conditions.append(LogicalDataModel.data_domain_id.is_(None))
    elif domain is not None:
        conditions.append(LogicalDataModel.data_domain_id == int(domain))
    if domains:
        # Unassigned can be combined with exact governed Domains without expanding a branch.
        domain_choices = []
        ids = [int(value) for value in domains if value != "unassigned"]
        if ids:
            domain_choices.append(LogicalDataModel.data_domain_id.in_(ids))
        if "unassigned" in domains:
            domain_choices.append(LogicalDataModel.data_domain_id.is_(None))
        conditions.append(or_(*domain_choices))
    conditions.extend(
        _search_conditions(
            search,
            LogicalDataModel.name,
            LogicalDataModel.code,
            LogicalDataModel.description,
        )
    )
    entity_counts = _published_entity_counts()
    attribute_counts = _published_attribute_counts_by_model()
    summary_row = db.execute(
        select(
            func.count(LogicalDataModel.id),
            func.coalesce(func.sum(entity_counts.c.entity_count), 0),
            func.coalesce(func.sum(attribute_counts.c.attribute_count), 0),
        )
        .outerjoin(
            entity_counts,
            entity_counts.c.model_id == LogicalDataModel.id,
        )
        .outerjoin(
            attribute_counts,
            attribute_counts.c.model_id == LogicalDataModel.id,
        )
        .where(*conditions)
    ).one()
    total, entity_total, attribute_total = (int(value) for value in summary_row)
    available_model_count = int(
        db.scalar(
            select(func.count(LogicalDataModel.id)).where(
                LogicalDataModel.status == "published"
            )
        )
        or 0
    )
    ordering_column = {"name": LogicalDataModel.name}[sort_by]
    ordering = (
        ordering_column.desc() if sort_direction == "desc" else ordering_column.asc()
    )
    rows = db.execute(
        select(
            LogicalDataModel.id,
            LogicalDataModel.name,
            LogicalDataModel.code,
            LogicalDataModel.description,
            LogicalDataModel.version,
            LogicalDataModel.status,
            Domain.name,
            func.coalesce(entity_counts.c.entity_count, 0),
            func.coalesce(attribute_counts.c.attribute_count, 0),
        )
        .outerjoin(
            entity_counts,
            entity_counts.c.model_id == LogicalDataModel.id,
        )
        .outerjoin(
            attribute_counts,
            attribute_counts.c.model_id == LogicalDataModel.id,
        )
        .outerjoin(Domain, Domain.id == LogicalDataModel.data_domain_id)
        .where(*conditions)
        .order_by(ordering, LogicalDataModel.id)
        .offset(offset)
        .limit(limit)
    ).all()
    return LogicalDataModelBrowsePage(
        items=[
            LogicalDataModelBrowseItem(
                id=model_id,
                name=name,
                code=code,
                description=description,
                version=version,
                status=status,
                data_domain=domain_name,
                entity_count=int(entity_count),
                attribute_count=int(attribute_count),
            )
            for (
                model_id,
                name,
                code,
                description,
                version,
                status,
                domain_name,
                entity_count,
                attribute_count,
            ) in rows
        ],
        total=total,
        offset=offset,
        limit=limit,
        summary=LogicalDataModelBrowseSummary(
            model_count=total,
            entity_count=entity_total,
            attribute_count=attribute_total,
        ),
        filters=LogicalDataModelBrowseFilters(
            domains=[
                LogicalDataModelDomainOption(
                    value=str(domain_id) if domain_id is not None else "unassigned",
                    label=domain_name or "Unassigned",
                    count=count,
                )
                for domain_id, domain_name, count in db.execute(
                    select(
                        LogicalDataModel.data_domain_id,
                        Domain.name,
                        func.count(LogicalDataModel.id),
                    )
                    .outerjoin(Domain, Domain.id == LogicalDataModel.data_domain_id)
                    .where(LogicalDataModel.status == "published")
                    .group_by(LogicalDataModel.data_domain_id, Domain.name)
                    .order_by(Domain.name)
                )
            ],
            statuses=["published"] if available_model_count else [],
        ),
    )


def _entity_ordering(sort_by: LogicalChildSort, sort_direction: SortDirection):
    if sort_by == "name":
        name_order = (
            LogicalEntity.name.desc()
            if sort_direction == "desc"
            else LogicalEntity.name.asc()
        )
        return (name_order, LogicalEntity.id)
    ordinal_order = (
        LogicalEntity.ordinal.desc()
        if sort_direction == "desc"
        else LogicalEntity.ordinal.asc()
    )
    name_order = (
        LogicalEntity.name.desc()
        if sort_direction == "desc"
        else LogicalEntity.name.asc()
    )
    return (
        LogicalEntity.ordinal.is_(None).asc(),
        ordinal_order,
        name_order,
        LogicalEntity.id,
    )


def _attribute_ordering(sort_by: LogicalChildSort, sort_direction: SortDirection):
    if sort_by == "name":
        name_order = (
            LogicalAttribute.name.desc()
            if sort_direction == "desc"
            else LogicalAttribute.name.asc()
        )
        return (name_order, LogicalAttribute.id)
    ordinal_order = (
        LogicalAttribute.ordinal.desc()
        if sort_direction == "desc"
        else LogicalAttribute.ordinal.asc()
    )
    name_order = (
        LogicalAttribute.name.desc()
        if sort_direction == "desc"
        else LogicalAttribute.name.asc()
    )
    return (
        LogicalAttribute.ordinal.is_(None).asc(),
        ordinal_order,
        name_order,
        LogicalAttribute.id,
    )


def list_logical_entities(
    db: Session,
    model_id: int,
    *,
    search: str,
    sort_by: LogicalChildSort,
    sort_direction: SortDirection,
    offset: int,
    limit: int,
) -> LogicalEntityBrowsePage:
    """Validate visible parent identity and list its published child concepts."""
    model = _require_published_model(db, model_id)
    conditions = [
        LogicalEntity.logical_data_model_id == model_id,
        LogicalEntity.status == "published",
    ]
    conditions.extend(
        _search_conditions(
            search,
            LogicalEntity.name,
            LogicalEntity.code,
            LogicalEntity.definition,
        )
    )
    total = db.scalar(select(func.count(LogicalEntity.id)).where(*conditions)) or 0
    counts = _published_attribute_counts_by_entity()
    rows = db.execute(
        select(
            LogicalEntity.id,
            LogicalEntity.logical_data_model_id,
            LogicalEntity.name,
            LogicalEntity.code,
            LogicalEntity.definition,
            LogicalEntity.status,
            LogicalEntity.ordinal,
            func.coalesce(counts.c.attribute_count, 0),
            func.coalesce(counts.c.primary_count, 0),
            func.coalesce(counts.c.foreign_count, 0),
        )
        .outerjoin(counts, counts.c.entity_id == LogicalEntity.id)
        .where(*conditions)
        .order_by(*_entity_ordering(sort_by, sort_direction))
        .offset(offset)
        .limit(limit)
    ).all()
    return LogicalEntityBrowsePage(
        model=_model_context(db, model),
        items=[
            LogicalEntityBrowseItem(
                id=entity_id,
                logical_data_model_id=entity_model_id,
                name=name,
                code=code,
                definition=definition,
                status=status,
                ordinal=ordinal,
                attribute_count=int(attribute_count),
                primary_identifier_attribute_count=int(primary_count),
                foreign_identifier_attribute_count=int(foreign_count),
            )
            for (
                entity_id,
                entity_model_id,
                name,
                code,
                definition,
                status,
                ordinal,
                attribute_count,
                primary_count,
                foreign_count,
            ) in rows
        ],
        total=total,
        offset=offset,
        limit=limit,
    )


def list_logical_attributes(
    db: Session,
    entity_id: int,
    *,
    search: str,
    sort_by: LogicalChildSort,
    sort_direction: SortDirection,
    offset: int,
    limit: int,
) -> LogicalAttributeBrowsePage:
    """Return published attributes and a joined, lightweight datatype identity."""
    parent = db.scalar(
        select(LogicalEntity)
        .join(
            LogicalDataModel,
            LogicalDataModel.id == LogicalEntity.logical_data_model_id,
        )
        .where(
            LogicalEntity.id == entity_id,
            LogicalEntity.status == "published",
            LogicalDataModel.status == "published",
        )
    )
    if parent is None:
        raise HTTPException(status_code=404, detail="Logical Entity not found")

    conditions = [
        LogicalAttribute.logical_entity_id == entity_id,
        LogicalAttribute.status == "published",
    ]
    conditions.extend(
        _search_conditions(
            search,
            LogicalAttribute.name,
            LogicalAttribute.code,
            LogicalAttribute.definition,
        )
    )
    total = db.scalar(select(func.count(LogicalAttribute.id)).where(*conditions)) or 0
    rows = db.execute(
        select(
            LogicalAttribute,
            LogicalDataType.id,
            LogicalDataType.name,
            LogicalDataType.code,
        )
        .outerjoin(
            LogicalDataType,
            (
                (LogicalDataType.id == LogicalAttribute.logical_data_type_id)
                & (LogicalDataType.status == "published")
            ),
        )
        .where(*conditions)
        .order_by(*_attribute_ordering(sort_by, sort_direction))
        .offset(offset)
        .limit(limit)
    ).all()
    return LogicalAttributeBrowsePage(
        model=_model_context(
            db, _require_published_model(db, parent.logical_data_model_id)
        ),
        entity=LogicalEntityBrowseReference.model_validate(parent),
        items=[
            _attribute_item(attribute, type_id, type_name, type_code)
            for attribute, type_id, type_name, type_code in rows
        ],
        total=total,
        offset=offset,
        limit=limit,
    )
