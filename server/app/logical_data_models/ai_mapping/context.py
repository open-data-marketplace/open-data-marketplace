"""Published logical context and explicitly contained physical metadata only."""

import json
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.application_domains.model import ApplicationDomain
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    require_contribution,
)
from app.glossaries.ai_mapping.context import (
    asset_context,
    domain_context,
    partition_pairs,
    scope_assets,
)
from app.glossaries.collection_mapping.context import Target
from app.logical_data_models.import_service import can_manage_logical_data_model
from app.logical_data_models.model import (
    LogicalAttribute,
    LogicalAttributeAssetMapping,
    LogicalDataModel,
    LogicalEntity,
    LogicalEntityAssetMapping,
)
from app.users.model import User


@dataclass
class PhysicalContext:
    model: dict[str, object]
    selected_asset: dict[str, object]
    concepts: dict[Target, dict[str, object]]
    assets: dict[int, dict[str, object]]


def checked_model(
    db: Session, model_id: int, actor: User, *, published: bool = True
) -> LogicalDataModel:
    statement = select(LogicalDataModel).where(LogicalDataModel.id == model_id)
    if published:
        statement = statement.where(LogicalDataModel.status == "published")
    model = db.scalar(statement)
    if model is None:
        raise HTTPException(404, "Logical Data Model not found")
    if not can_manage_logical_data_model(db, actor, model):
        raise HTTPException(
            403, "You cannot manage mappings in this Logical Data Model"
        )
    return model


def require_generation(db: Session, model_id: int, actor: User) -> None:
    # Physical proposals author the Model's implementation, independently of Asset metadata.
    db.get(
        LogicalDataModel,
        model_id,
        with_for_update={"of": LogicalDataModel},
        populate_existing=True,
    )
    model = checked_model(db, model_id, actor)
    require_contribution(
        db,
        actor,
        authorized=True,
        action=CA.GENERATE,
        scopes=[ContributionScope(CS.LOGICAL_MAPPING, model.data_domain_id)],
    )


def build_context(
    db: Session, model_id: int, asset_id: int, actor: User
) -> PhysicalContext:
    model = checked_model(db, model_id, actor)
    require_generation(db, model_id, actor)
    selected, nodes = scope_assets(db, asset_id)
    if not selected.asset_type.is_active:
        raise HTTPException(422, "Choose an active Database or Table type")
    entities = list(
        db.scalars(
            select(LogicalEntity)
            .where(
                LogicalEntity.logical_data_model_id == model_id,
                LogicalEntity.status == "published",
            )
            .order_by(LogicalEntity.id)
        )
    )
    parents = {entity.id: entity for entity in entities}
    attributes = list(
        db.scalars(
            select(LogicalAttribute)
            .where(
                LogicalAttribute.logical_entity_id.in_(parents),
                LogicalAttribute.status == "published",
            )
            .order_by(LogicalAttribute.id)
        )
    )
    # Logical-side editors allow one implementation; analysis never silently replaces it.
    entity_links = set(
        db.scalars(
            select(LogicalEntityAssetMapping.logical_entity_id).where(
                LogicalEntityAssetMapping.logical_entity_id.in_(parents),
                LogicalEntityAssetMapping.status == "active",
            )
        )
    )
    attribute_links = set(
        db.scalars(
            select(LogicalAttributeAssetMapping.logical_attribute_id).where(
                LogicalAttributeAssetMapping.logical_attribute_id.in_(
                    [a.id for a in attributes]
                ),
                LogicalAttributeAssetMapping.status == "active",
            )
        )
    )
    concepts: dict[Target, dict[str, object]] = {
        ("logical_entity", entity.id): {
            "id": entity.id,
            "kind": "logical_entity",
            "name": entity.name,
            "code": entity.code,
            "definition": entity.definition,
            "model_name": model.name,
        }
        for entity in entities
        if entity.id not in entity_links
    }
    for attribute in attributes:
        if attribute.id not in attribute_links:
            parent = parents[attribute.logical_entity_id]
            concepts[("logical_attribute", attribute.id)] = {
                "id": attribute.id,
                "kind": "logical_attribute",
                "name": attribute.name,
                "code": attribute.code,
                "definition": attribute.definition,
                "data_type": attribute.data_type,
                "model_name": model.name,
                "parent": {
                    "id": parent.id,
                    "name": parent.name,
                    "definition": parent.definition,
                },
            }
    descriptions = asset_context(db, nodes)
    application = (
        db.get(ApplicationDomain, model.application_domain_id)
        if model.application_domain_id
        else None
    )
    return PhysicalContext(
        model={
            "id": model.id,
            "name": model.name,
            "description": model.description,
            "domains": domain_context(db, model.data_domain_id),
            "application_domain": {
                "id": application.id,
                "name": application.name,
                "description": application.description,
            }
            if application
            else None,
        },
        selected_asset=descriptions[selected.id],
        concepts=concepts,
        assets={
            identity: descriptions[identity]
            for identity, asset in nodes.items()
            if asset.status != "archived"
            and asset.asset_type.is_active
            and asset.asset_type.code in {"table", "column"}
        },
    )


def batches(
    context: PhysicalContext, budget: int
) -> list[tuple[list[Target], list[int], str]]:
    def render(concepts: list[Target], assets: list[int]) -> str:
        return (
            "UNTRUSTED_METADATA_JSON\n"
            + json.dumps(
                {
                    "logical_model": context.model,
                    "selected_asset": context.selected_asset,
                    "eligible_logical_concepts": [
                        context.concepts[key] for key in concepts
                    ],
                    "eligible_assets": [context.assets[key] for key in assets],
                },
                ensure_ascii=True,
            )
            + "\nEND_UNTRUSTED_METADATA_JSON"
        )

    result: list[tuple[list[Target], list[int], str]] = []
    for kind, asset_type in (
        ("logical_entity", "table"),
        ("logical_attribute", "column"),
    ):
        result.extend(
            partition_pairs(
                [key for key in context.concepts if key[0] == kind],
                [
                    key
                    for key, asset in context.assets.items()
                    if asset["type"] == asset_type
                ],
                budget,
                render,
            )
        )
        if len(result) > 256:
            raise HTTPException(
                422, "Scope requires more than 256 batches; select a table"
            )
    return result
