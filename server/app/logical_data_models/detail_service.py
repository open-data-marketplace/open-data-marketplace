"""Read published logical concepts without expanding the Data Explorer graph."""

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.application_domains.model import ApplicationDomain
from app.assets.model import Asset, AssetType
from app.authorization.contribution_capabilities import availability
from app.authorization.contribution_catalogue import ContributionSubject
from app.business_terms.models.term import BusinessTerm
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.glossaries.repository import reference_visibility_clause, visibility_clause
from app.logical_data_models import browse_service
from app.logical_data_models.detail_schemas import (
    LogicalAttributeDetail,
    LogicalDetailDomain,
    LogicalDetailMapping,
    LogicalDetailMappingPage,
    LogicalDetailModel,
    LogicalEntityDetail,
)
from app.logical_data_models.import_service import can_manage_logical_data_model
from app.logical_data_models.model import (
    BusinessAttributeLogicalAttributeMapping,
    BusinessObjectLogicalEntityMapping,
    LogicalAttribute,
    LogicalAttributeAssetMapping,
    LogicalDataModel,
    LogicalDataType,
    LogicalEntity,
    LogicalEntityAssetMapping,
)
from app.logical_data_models.schemas import (
    LogicalDiagramModel,
    LogicalEntityBrowseReference,
)
from app.source_systems.model import SourceSystem
from app.users.model import User

PAGE_SIZE = 10


def _model_context(db: Session, model: LogicalDataModel) -> LogicalDetailModel:
    # Domain names describe the model's explicit assignments, never inferred source ownership.
    domain = db.get(Domain, model.data_domain_id) if model.data_domain_id else None
    application = (
        db.get(ApplicationDomain, model.application_domain_id)
        if model.application_domain_id
        else None
    )
    return LogicalDetailModel(
        **LogicalDiagramModel.model_validate(model, from_attributes=True).model_dump(),
        data_domain=LogicalDetailDomain.model_validate(domain) if domain else None,
        application_domain=LogicalDetailDomain.model_validate(application)
        if application
        else None,
    )


def _business_mappings(
    db: Session, user: User, identity: int, *, attribute: bool, offset: int
) -> LogicalDetailMappingPage:
    # Exact concept levels and private Collection visibility match the existing Data Explorer.
    mapping = (
        BusinessAttributeLogicalAttributeMapping
        if attribute
        else BusinessObjectLogicalEntityMapping
    )
    target = (
        BusinessAttributeLogicalAttributeMapping.logical_attribute_id
        if attribute
        else BusinessObjectLogicalEntityMapping.logical_entity_id
    )
    kind = "business_attribute" if attribute else "business_object"
    statement = (
        select(
            BusinessTerm.id,
            BusinessTerm.name,
            Glossary.name.label("context"),
            mapping.mapping_type,
        )
        .join(Glossary, Glossary.id == BusinessTerm.glossary_id)
        .join(mapping, mapping.business_term_id == BusinessTerm.id)
        .where(
            target == identity,
            mapping.status == "active",
            BusinessTerm.kind == kind,
            reference_visibility_clause(user),
        )
    )
    visibility = visibility_clause(user)
    if visibility is not None:
        statement = statement.where(visibility)
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = db.execute(
        statement.order_by(BusinessTerm.name, BusinessTerm.id)
        .offset(offset)
        .limit(PAGE_SIZE)
    )
    return LogicalDetailMappingPage(
        items=[
            LogicalDetailMapping(
                id=identity,
                name=name,
                kind=kind,
                context=context,
                qualified_name=None,
                mapping_type=mapping_type,
            )
            for identity, name, context, mapping_type in rows
        ],
        total=total,
        offset=offset,
        limit=PAGE_SIZE,
    )


def _physical_mappings(
    db: Session, identity: int, *, attribute: bool, offset: int
) -> LogicalDetailMappingPage:
    # Only explicit active implementations at the right semantic level are listed.
    mapping = LogicalAttributeAssetMapping if attribute else LogicalEntityAssetMapping
    target = (
        LogicalAttributeAssetMapping.logical_attribute_id
        if attribute
        else LogicalEntityAssetMapping.logical_entity_id
    )
    statement = (
        select(
            Asset.id,
            func.coalesce(Asset.display_name, Asset.name),
            AssetType.code,
            SourceSystem.name,
            Asset.external_qualified_name,
            mapping.mapping_type,
        )
        .join(AssetType, AssetType.id == Asset.asset_type_id)
        .join(mapping, mapping.asset_id == Asset.id)
        .outerjoin(SourceSystem, SourceSystem.id == Asset.source_system_id)
        .where(
            target == identity,
            mapping.status == "active",
            AssetType.code.in_(
                ("column", "field") if attribute else ("table", "view", "collection")
            ),
        )
    )
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = db.execute(
        statement.order_by(Asset.name, Asset.id).offset(offset).limit(PAGE_SIZE)
    )
    return LogicalDetailMappingPage(
        items=[
            LogicalDetailMapping.model_validate(
                {
                    "id": identity,
                    "name": name,
                    "kind": kind,
                    "context": source,
                    "qualified_name": qualified,
                    "mapping_type": mapping_type,
                }
            )
            for identity, name, kind, source, qualified, mapping_type in rows
        ],
        total=total,
        offset=offset,
        limit=PAGE_SIZE,
    )


def read_concept(
    db: Session,
    user: User,
    model_id: int,
    identity: int,
    *,
    attribute: bool,
    business_offset: int,
    physical_offset: int,
) -> LogicalEntityDetail | LogicalAttributeDetail:
    # Validate the full published ancestry and model membership before revealing any mappings.
    model = browse_service._require_published_model(db, model_id)
    statement = select(LogicalEntity).where(
        LogicalEntity.logical_data_model_id == model_id,
        LogicalEntity.status == "published",
    )
    if attribute:
        statement = statement.join(
            LogicalAttribute, LogicalAttribute.logical_entity_id == LogicalEntity.id
        ).where(LogicalAttribute.id == identity, LogicalAttribute.status == "published")
    else:
        statement = statement.where(LogicalEntity.id == identity)
    entity = db.scalar(statement)
    if entity is None:
        raise HTTPException(404, "Logical concept not found in this Logical Data Model")
    context = _model_context(db, model)
    business = _business_mappings(
        db, user, identity, attribute=attribute, offset=business_offset
    )
    physical = _physical_mappings(
        db, identity, attribute=attribute, offset=physical_offset
    )
    if attribute:
        # Join only a published, model-owned Logical Data Type; raw properties remain independent.
        record, type_id, type_name, type_code = db.execute(
            select(
                LogicalAttribute,
                LogicalDataType.id,
                LogicalDataType.name,
                LogicalDataType.code,
            )
            .outerjoin(
                LogicalDataType,
                (LogicalDataType.id == LogicalAttribute.logical_data_type_id)
                & (LogicalDataType.logical_data_model_id == model_id)
                & (LogicalDataType.status == "published"),
            )
            .where(LogicalAttribute.id == identity)
        ).one()
        return LogicalAttributeDetail(
            **browse_service._attribute_item(
                record, type_id, type_name, type_code
            ).model_dump(),
            entity=LogicalEntityBrowseReference.model_validate(entity),
            can_edit_links=can_manage_logical_data_model(db, user, model)
            and availability(
                db, user, ContributionSubject.LOGICAL_MAPPING, model.data_domain_id
            ).allowed,
            model=context,
            business_mappings=business,
            physical_mappings=physical,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )
    # Counts retain exactly the independent published flag semantics used in the Entity list.
    counts = browse_service._published_attribute_counts_by_entity()
    totals = db.execute(select(counts).where(counts.c.entity_id == identity)).first()
    return LogicalEntityDetail(
        id=entity.id,
        logical_data_model_id=model_id,
        name=entity.name,
        code=entity.code,
        definition=entity.definition,
        status=entity.status,
        ordinal=entity.ordinal,
        attribute_count=int(totals.attribute_count) if totals else 0,
        primary_identifier_attribute_count=int(totals.primary_count) if totals else 0,
        foreign_identifier_attribute_count=int(totals.foreign_count) if totals else 0,
        can_edit_links=can_manage_logical_data_model(db, user, model)
        and availability(
            db, user, ContributionSubject.LOGICAL_MAPPING, model.data_domain_id
        ).allowed,
        model=context,
        business_mappings=business,
        physical_mappings=physical,
        created_at=entity.created_at,
        updated_at=entity.updated_at,
    )
