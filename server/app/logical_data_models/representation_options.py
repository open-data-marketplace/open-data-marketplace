"""Published logical choices shared by Business and physical Asset editors."""

from fastapi import HTTPException
from sqlalchemy import Row, select
from sqlalchemy.orm import Session

from app.logical_data_models.model import (
    LogicalAttribute,
    LogicalDataModel,
    LogicalEntity,
)
from app.logical_data_models.representation_schemas import LogicalRepresentationOption


def published_concepts(attribute: bool):
    # Published models, parent Entities and Attributes share the catalogue's normal read boundary.
    statement = (
        select(
            LogicalEntity.id,
            LogicalEntity.name,
            LogicalEntity.code,
            LogicalDataModel.id.label("model_id"),
            LogicalDataModel.name.label("model_name"),
            LogicalEntity.name.label("parent_name"),
        )
        .join(
            LogicalDataModel, LogicalDataModel.id == LogicalEntity.logical_data_model_id
        )
        .where(
            LogicalDataModel.status == "published", LogicalEntity.status == "published"
        )
    )
    if attribute:
        statement = (
            select(
                LogicalAttribute.id,
                LogicalAttribute.name,
                LogicalAttribute.code,
                LogicalDataModel.id.label("model_id"),
                LogicalDataModel.name.label("model_name"),
                LogicalEntity.name.label("parent_name"),
            )
            .select_from(LogicalAttribute)
            .join(LogicalEntity, LogicalEntity.id == LogicalAttribute.logical_entity_id)
            .join(
                LogicalDataModel,
                LogicalDataModel.id == LogicalEntity.logical_data_model_id,
            )
            .where(
                LogicalDataModel.status == "published",
                LogicalEntity.status == "published",
                LogicalAttribute.status == "published",
            )
        )
    return statement


def logical_option(
    db: Session, identity: int, attribute: bool
) -> LogicalRepresentationOption:
    # Invalid or unpublished target identities never expose hidden logical metadata.
    concept = LogicalAttribute if attribute else LogicalEntity
    row = db.execute(
        published_concepts(attribute).where(concept.id == identity)
    ).first()
    if row is None:
        raise HTTPException(
            422,
            "Choose an available Logical Attribute."
            if attribute
            else "Choose an available Logical Entity.",
        )
    return serialize_logical_option(row, attribute)


def serialize_logical_option(
    row: Row[int, str, str, int, str, str], attribute: bool
) -> LogicalRepresentationOption:
    # Serialize search rows directly so a 25-item picker uses one query rather than one per option.
    identity, name, code, model_id, model_name, parent_name = row
    return LogicalRepresentationOption(
        id=identity,
        name=name,
        kind="logical_attribute" if attribute else "logical_entity",
        model_id=model_id,
        context=" · ".join([model_name, *([parent_name] if attribute else []), code]),
    )


def model_option(db: Session, identity: int) -> LogicalRepresentationOption:
    # Model scope is a search filter and cannot turn an unpublished model into a selectable container.
    model = db.scalar(
        select(LogicalDataModel).where(
            LogicalDataModel.id == identity, LogicalDataModel.status == "published"
        )
    )
    if model is None:
        raise HTTPException(422, "Choose an available Logical Data Model.")
    return LogicalRepresentationOption(
        id=model.id,
        name=model.name,
        kind="logical_data_model",
        model_id=model.id,
        context=model.code,
    )
