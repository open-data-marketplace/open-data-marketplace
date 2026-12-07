"""Seed the additive Logical Data Model demo portfolio.

Run after the standard demo seed pipeline has populated business and technical
catalogue prerequisites:

    uv run python -m scripts.seed_logical_data_models \
        --database-name marketplace --confirm
"""

from __future__ import annotations

import argparse
import json
import logging
from collections import defaultdict
from dataclasses import asdict, dataclass

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.assets.default_metamodel import CONTAINS_CODE
from app.assets.model import (
    Asset,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.audit.context import AuditContext, bind_audit_context
from app.core.config import application_environment
from app.core.database.session import SessionLocal, engine
from app.logical_data_models.model import (
    LogicalAttribute,
    LogicalAttributeAssetMapping,
    LogicalDataModel,
    LogicalDataModelRelationship,
    LogicalDataType,
    LogicalEntity,
    LogicalEntityAssetMapping,
    LogicalRelationship,
    LogicalRelationshipAttributePair,
)
from app.source_systems.model import SourceSystem
from scripts.reference_logical_data_models import (
    LOGICAL_RELATIONSHIPS,
    MODEL_RELATIONSHIPS,
    MODELS,
    PHYSICAL_ENTITY_MAPPINGS,
    LogicalAttributeDefinition,
    LogicalDataModelDefinition,
    LogicalDataTypeDefinition,
    LogicalEntityDefinition,
    LogicalRelationshipDefinition,
    validate_definitions,
)

logger = logging.getLogger(__name__)
EXTERNAL_SOURCE = "marketplace_logical_demo"
OWNED_STATUS = "published"


@dataclass(frozen=True)
class ModelSeedCount:
    code: str
    entities: int
    attributes: int


@dataclass(frozen=True)
class SeedResult:
    models_created: int
    data_types_created: int
    entities_created: int
    attributes_created: int
    logical_relationships_created: int
    model_relationships_created: int
    entity_mappings_created: int
    attribute_mappings_created: int
    physical_mappings_unavailable: int
    model_counts: tuple[ModelSeedCount, ...]


def _external_key(kind: str, *parts: str) -> str:
    """Provide deterministic identities for records owned by this seed."""
    return ":".join((kind, *parts))


def _assert_owned_values(
    existing: object, values: dict[str, object], description: str
) -> None:
    """Preserve user edits by refusing to refresh a seed record that has drifted."""
    differences = [
        name for name, expected in values.items() if getattr(existing, name) != expected
    ]
    if differences:
        raise RuntimeError(
            f"Seed-owned {description} differs in {', '.join(differences)}; "
            "preserving the existing record."
        )


def _resolve_model(
    db: Session, definition: LogicalDataModelDefinition
) -> tuple[LogicalDataModel, bool]:
    external_key = _external_key("model", definition.code)
    values: dict[str, object] = {
        "name": definition.name,
        "code": definition.code,
        "description": definition.description,
        "version": definition.version,
        "status": OWNED_STATUS,
        "external_source": EXTERNAL_SOURCE,
        "external_key": external_key,
    }
    by_code = list(
        db.scalars(
            select(LogicalDataModel).where(LogicalDataModel.code == definition.code)
        )
    )
    by_key = list(
        db.scalars(
            select(LogicalDataModel).where(
                LogicalDataModel.external_source == EXTERNAL_SOURCE,
                LogicalDataModel.external_key == external_key,
            )
        )
    )
    if len(by_code) > 1 or len(by_key) > 1:
        raise RuntimeError(
            f"Ambiguous Logical Data Model identity {definition.code!r}."
        )
    if by_code and by_key and by_code[0].id != by_key[0].id:
        raise RuntimeError(
            f"Logical Data Model code and seed key resolve to different records for "
            f"{definition.code!r}."
        )
    existing = by_code[0] if by_code else by_key[0] if by_key else None
    if existing is not None:
        _assert_owned_values(
            existing, values, f"Logical Data Model {definition.code!r}"
        )
        return existing, False
    model = LogicalDataModel(**values)
    db.add(model)
    db.flush()
    return model, True


def _resolve_type(
    db: Session,
    model_id: int,
    model_code: str,
    definition: LogicalDataTypeDefinition,
) -> tuple[LogicalDataType, bool]:
    external_key = _external_key("type", model_code, definition.code)
    values: dict[str, object] = {
        "logical_data_model_id": model_id,
        "name": definition.name,
        "code": definition.code,
        "description": definition.description,
        "base_data_type": definition.base_data_type,
        "default_length": definition.default_length,
        "default_precision": definition.default_precision,
        "default_scale": definition.default_scale,
        "format_pattern": definition.format_pattern,
        "allowed_values": None,
        "status": OWNED_STATUS,
        "external_key": external_key,
    }
    by_code = list(
        db.scalars(
            select(LogicalDataType).where(
                LogicalDataType.logical_data_model_id == model_id,
                LogicalDataType.code == definition.code,
            )
        )
    )
    by_key = list(
        db.scalars(
            select(LogicalDataType).where(
                LogicalDataType.logical_data_model_id == model_id,
                LogicalDataType.external_key == external_key,
            )
        )
    )
    if len(by_code) > 1 or len(by_key) > 1:
        raise RuntimeError(f"Ambiguous Logical Data Type identity {definition.code!r}.")
    if by_code and by_key and by_code[0].id != by_key[0].id:
        raise RuntimeError(
            f"Logical Data Type identity conflicts for {definition.code!r}."
        )
    existing = by_code[0] if by_code else by_key[0] if by_key else None
    if existing is not None:
        _assert_owned_values(existing, values, f"Logical Data Type {definition.code!r}")
        return existing, False
    data_type = LogicalDataType(**values)
    db.add(data_type)
    return data_type, True


def _resolve_entity(
    db: Session,
    model_id: int,
    model_code: str,
    definition: LogicalEntityDefinition,
    ordinal: int,
) -> tuple[LogicalEntity, bool]:
    external_key = _external_key("entity", model_code, definition.code)
    values: dict[str, object] = {
        "logical_data_model_id": model_id,
        "name": definition.name,
        "code": definition.code,
        "definition": definition.definition,
        "status": OWNED_STATUS,
        "external_key": external_key,
        "ordinal": ordinal,
    }
    by_code = list(
        db.scalars(
            select(LogicalEntity).where(
                LogicalEntity.logical_data_model_id == model_id,
                LogicalEntity.code == definition.code,
            )
        )
    )
    by_key = list(
        db.scalars(
            select(LogicalEntity).where(
                LogicalEntity.logical_data_model_id == model_id,
                LogicalEntity.external_key == external_key,
            )
        )
    )
    if len(by_code) > 1 or len(by_key) > 1:
        raise RuntimeError(f"Ambiguous Logical Entity identity {definition.code!r}.")
    if by_code and by_key and by_code[0].id != by_key[0].id:
        raise RuntimeError(
            f"Logical Entity identity conflicts for {definition.code!r}."
        )
    existing = by_code[0] if by_code else by_key[0] if by_key else None
    if existing is not None:
        _assert_owned_values(existing, values, f"Logical Entity {definition.code!r}")
        return existing, False
    entity = LogicalEntity(**values)
    db.add(entity)
    return entity, True


def _resolve_attribute(
    db: Session,
    entity: LogicalEntity,
    model_code: str,
    entity_definition: LogicalEntityDefinition,
    definition: LogicalAttributeDefinition,
    data_type: LogicalDataType,
    ordinal: int,
) -> tuple[LogicalAttribute, bool]:
    external_key = _external_key(
        "attribute", model_code, entity_definition.code, definition.code
    )
    values: dict[str, object] = {
        "logical_entity_id": entity.id,
        "logical_data_type_id": data_type.id,
        "name": definition.name,
        "code": definition.code,
        "definition": definition.definition,
        "ordinal": ordinal,
        "data_type": _native_type(data_type),
        "length": data_type.default_length,
        "precision": data_type.default_precision,
        "scale": data_type.default_scale,
        "is_primary_identifier": definition.is_primary_identifier,
        "is_foreign_identifier": definition.is_foreign_identifier,
        "is_mandatory": definition.is_mandatory,
        "is_functionally_mandatory": definition.is_functionally_mandatory,
        "is_personal_data": definition.is_personal_data,
        "gdpr_rating": definition.gdpr_rating,
        "status": OWNED_STATUS,
        "external_key": external_key,
    }
    by_code = list(
        db.scalars(
            select(LogicalAttribute).where(
                LogicalAttribute.logical_entity_id == entity.id,
                LogicalAttribute.code == definition.code,
            )
        )
    )
    by_key = list(
        db.scalars(
            select(LogicalAttribute).where(
                LogicalAttribute.logical_entity_id == entity.id,
                LogicalAttribute.external_key == external_key,
            )
        )
    )
    if len(by_code) > 1 or len(by_key) > 1:
        raise RuntimeError(
            f"Ambiguous Logical Attribute identity "
            f"{entity_definition.code}.{definition.code}."
        )
    if by_code and by_key and by_code[0].id != by_key[0].id:
        raise RuntimeError(
            f"Logical Attribute identity conflicts for "
            f"{entity_definition.code}.{definition.code}."
        )
    existing = by_code[0] if by_code else by_key[0] if by_key else None
    description = f"Logical Attribute {entity_definition.code}.{definition.code}"
    if existing is not None:
        _assert_owned_values(existing, values, description)
        return existing, False
    attribute = LogicalAttribute(**values)
    db.add(attribute)
    return attribute, True


def _native_type(data_type: LogicalDataType) -> str:
    """Render logical type metadata in each attribute's native type field."""
    if data_type.base_data_type is None:
        raise RuntimeError(f"Logical Data Type {data_type.code!r} has no base type.")
    if data_type.base_data_type == "decimal":
        return f"DECIMAL({data_type.default_precision},{data_type.default_scale})"
    if data_type.default_length is not None:
        return f"{data_type.base_data_type.upper()}({data_type.default_length})"
    return data_type.base_data_type.upper()


def _resolve_logical_relationship(
    db: Session,
    model: LogicalDataModel,
    source: LogicalEntity,
    target: LogicalEntity,
    definition: LogicalRelationshipDefinition,
    attributes: dict[tuple[str, str, str], LogicalAttribute],
) -> tuple[LogicalRelationship, bool]:
    external_key = _external_key(
        "relationship",
        definition.model_code,
        definition.source_entity_code,
        definition.target_model_code,
        definition.target_entity_code,
        definition.name.upper().replace(" ", "_"),
    )
    values: dict[str, object] = {
        "logical_data_model_id": model.id,
        "source_entity_id": source.id,
        "target_entity_id": target.id,
        "name": definition.name,
        "inverse_name": definition.inverse_name,
        "definition": definition.definition,
        "source_cardinality": definition.source_cardinality,
        "target_cardinality": definition.target_cardinality,
        "is_identifying": definition.is_identifying,
        "status": OWNED_STATUS,
        "external_key": external_key,
    }
    by_key = list(
        db.scalars(
            select(LogicalRelationship).where(
                LogicalRelationship.logical_data_model_id == model.id,
                LogicalRelationship.external_key == external_key,
            )
        )
    )
    by_natural_key = list(
        db.scalars(
            select(LogicalRelationship).where(
                LogicalRelationship.logical_data_model_id == model.id,
                LogicalRelationship.source_entity_id == source.id,
                LogicalRelationship.target_entity_id == target.id,
                LogicalRelationship.name == definition.name,
            )
        )
    )
    if len(by_key) > 1 or len(by_natural_key) > 1:
        raise RuntimeError(f"Ambiguous Logical Relationship {external_key!r}.")
    if by_key and by_natural_key and by_key[0].id != by_natural_key[0].id:
        raise RuntimeError(
            f"Logical Relationship identity conflicts for {external_key!r}."
        )
    existing = by_key[0] if by_key else by_natural_key[0] if by_natural_key else None
    created = existing is None
    if existing is not None:
        _assert_owned_values(existing, values, f"Logical Relationship {external_key!r}")
        relationship = existing
    else:
        relationship = LogicalRelationship(**values)
        db.add(relationship)
    if (
        definition.source_attribute_code is not None
        and definition.target_attribute_code is not None
    ):
        # The pair records the actual scoped reference keys behind the optional many-to-one relationship.
        db.flush()
        source_attribute = attributes[
            definition.model_code,
            definition.source_entity_code,
            definition.source_attribute_code,
        ]
        target_attribute = attributes[
            definition.target_model_code,
            definition.target_entity_code,
            definition.target_attribute_code,
        ]
        pairs = list(
            db.scalars(
                select(LogicalRelationshipAttributePair).where(
                    LogicalRelationshipAttributePair.relationship_id == relationship.id
                )
            )
        )
        expected = (source_attribute.id, target_attribute.id)
        if pairs and (
            len(pairs) != 1
            or (pairs[0].source_attribute_id, pairs[0].target_attribute_id) != expected
        ):
            raise RuntimeError(
                f"Conflicting reviewed attribute pair on {external_key!r}; preserved for review."
            )
        if not pairs:
            db.add(
                LogicalRelationshipAttributePair(
                    relationship_id=relationship.id,
                    source_entity_id=source.id,
                    target_entity_id=target.id,
                    source_attribute_id=source_attribute.id,
                    target_attribute_id=target_attribute.id,
                    ordinal=0,
                )
            )
    return relationship, created


def _resolve_model_relationship(
    db: Session,
    source: LogicalDataModel,
    target: LogicalDataModel,
    relationship_type: str,
    description: str,
) -> tuple[LogicalDataModelRelationship, bool]:
    values: dict[str, object] = {
        "source_model_id": source.id,
        "target_model_id": target.id,
        "relationship_type": relationship_type,
        "description": description,
        "status": "active",
    }
    existing = db.scalar(
        select(LogicalDataModelRelationship).where(
            LogicalDataModelRelationship.source_model_id == source.id,
            LogicalDataModelRelationship.target_model_id == target.id,
            LogicalDataModelRelationship.relationship_type == relationship_type,
        )
    )
    if existing is not None:
        _assert_owned_values(existing, values, "Logical Data Model relationship")
        return existing, False
    relationship = LogicalDataModelRelationship(**values)
    db.add(relationship)
    return relationship, True


def _resolve_table_asset(
    db: Session, source_system_code: str, table_name: str, domain_key: str
) -> Asset | None:
    # Resolve the domain catalog explicitly; shared platform names are not a domain boundary.
    from scripts.seed_dap_technical_assets import DOMAIN_ASSETS, _qualified_name

    definition = next(item for item in DOMAIN_ASSETS if item.domain_key == domain_key)
    table = next(item for item in definition.tables if item.name == table_name)
    identity = _qualified_name(
        source_system_code,
        definition.catalog_name,
        definition.schemas[table.schema_index],
        table_name,
    )
    candidates = list(
        db.scalars(
            select(Asset)
            .join(AssetType, AssetType.id == Asset.asset_type_id)
            .join(SourceSystem, SourceSystem.id == Asset.source_system_id)
            .where(
                SourceSystem.code == source_system_code,
                SourceSystem.is_active.is_(True),
                Asset.external_qualified_name == identity,
                AssetType.code == "table",
                AssetType.is_active.is_(True),
                Asset.status == "active",
            )
        )
    )
    if len(candidates) > 1:
        raise RuntimeError(
            f"Multiple active table Assets named {table_name!r} in "
            f"Source System {source_system_code!r}."
        )
    return candidates[0] if candidates else None


def _resolve_column_asset(db: Session, table: Asset, column_name: str) -> Asset | None:
    candidates = list(
        db.scalars(
            select(Asset)
            .join(AssetType, AssetType.id == Asset.asset_type_id)
            .join(
                AssetRelationship,
                AssetRelationship.target_asset_id == Asset.id,
            )
            .join(
                AssetRelationshipType,
                AssetRelationshipType.id == AssetRelationship.relationship_type_id,
            )
            .where(
                AssetRelationship.source_asset_id == table.id,
                AssetRelationshipType.code == CONTAINS_CODE,
                AssetRelationshipType.is_active.is_(True),
                AssetType.code == "column",
                AssetType.is_active.is_(True),
                Asset.name == column_name,
                Asset.status == "active",
            )
        )
    )
    if len(candidates) > 1:
        raise RuntimeError(
            f"Multiple active column Assets named {column_name!r} under "
            f"table Asset {table.name!r}."
        )
    return candidates[0] if candidates else None


def _seed_physical_mappings(
    db: Session,
    entities: dict[tuple[str, str], LogicalEntity],
    attributes: dict[tuple[str, str, str], LogicalAttribute],
) -> tuple[int, int, int]:
    entity_mappings_created = attribute_mappings_created = unavailable = 0
    for definition in PHYSICAL_ENTITY_MAPPINGS:
        entity = entities[(definition.model_code, definition.entity_code)]
        table = _resolve_table_asset(
            db,
            definition.source_system_code,
            definition.table_name,
            definition.domain_key,
        )
        if table is None:
            unavailable += 1 + len(definition.attributes)
            logger.warning(
                "Optional physical mappings unavailable for %s.%s: table Asset "
                "%s was not found in Source System %s.",
                definition.model_code,
                definition.entity_code,
                definition.table_name,
                definition.source_system_code,
            )
            continue
        existing_entity_mapping = db.scalar(
            select(LogicalEntityAssetMapping).where(
                LogicalEntityAssetMapping.logical_entity_id == entity.id,
                LogicalEntityAssetMapping.asset_id == table.id,
            )
        )
        if existing_entity_mapping is None:
            db.add(
                LogicalEntityAssetMapping(
                    logical_entity_id=entity.id,
                    asset_id=table.id,
                    mapping_type=definition.mapping_type,
                    status="active",
                )
            )
            entity_mappings_created += 1
        else:
            _assert_owned_values(
                existing_entity_mapping,
                {
                    "logical_entity_id": entity.id,
                    "asset_id": table.id,
                    "mapping_type": definition.mapping_type,
                    "status": "active",
                },
                f"Logical Entity mapping {definition.model_code}.{definition.entity_code}",
            )

        for attribute_mapping in definition.attributes:
            logical_attribute = attributes[
                (
                    definition.model_code,
                    definition.entity_code,
                    attribute_mapping.logical_attribute_code,
                )
            ]
            column = _resolve_column_asset(
                db, table, attribute_mapping.physical_attribute_name
            )
            if column is None:
                unavailable += 1
                logger.warning(
                    "Optional physical attribute mapping unavailable for %s.%s.%s: "
                    "column Asset %s was not found under %s.%s.",
                    definition.model_code,
                    definition.entity_code,
                    attribute_mapping.logical_attribute_code,
                    attribute_mapping.physical_attribute_name,
                    definition.source_system_code,
                    definition.table_name,
                )
                continue
            existing_attribute_mapping = db.scalar(
                select(LogicalAttributeAssetMapping).where(
                    LogicalAttributeAssetMapping.logical_attribute_id
                    == logical_attribute.id,
                    LogicalAttributeAssetMapping.asset_id == column.id,
                )
            )
            if existing_attribute_mapping is None:
                db.add(
                    LogicalAttributeAssetMapping(
                        logical_attribute_id=logical_attribute.id,
                        asset_id=column.id,
                        mapping_type="EXACT",
                        status="active",
                    )
                )
                attribute_mappings_created += 1
            else:
                _assert_owned_values(
                    existing_attribute_mapping,
                    {
                        "logical_attribute_id": logical_attribute.id,
                        "asset_id": column.id,
                        "mapping_type": "EXACT",
                        "status": "active",
                    },
                    "Logical Attribute mapping "
                    f"{definition.model_code}.{definition.entity_code}."
                    f"{attribute_mapping.logical_attribute_code}",
                )
    return entity_mappings_created, attribute_mappings_created, unavailable


def _validate_persisted_portfolio(
    db: Session,
    models: dict[str, LogicalDataModel],
    entities: dict[tuple[str, str], LogicalEntity],
    attributes: dict[tuple[str, str, str], LogicalAttribute],
) -> tuple[ModelSeedCount, ...]:
    """Count only stable identities owned by this demo seed, not all catalogue records."""
    owned_models = list(
        db.scalars(
            select(LogicalDataModel).where(
                LogicalDataModel.external_source == EXTERNAL_SOURCE
            )
        )
    )
    expected_codes = {definition.code for definition in MODELS}
    if {model.code for model in owned_models} != expected_codes:
        raise RuntimeError(
            "The Logical Data Model demo marker must identify exactly the "
            "declared demo models."
        )
    model_counts: list[ModelSeedCount] = []
    for definition in MODELS:
        model = models[definition.code]
        model_entity_ids = {
            entities[(definition.code, item.code)].id for item in definition.entities
        }
        attribute_keys = [
            _external_key("attribute", definition.code, entity.code, attribute.code)
            for entity in definition.entities
            for attribute in entity.attributes
        ]
        entity_count = (
            db.scalar(
                select(func.count(LogicalEntity.id)).where(
                    LogicalEntity.logical_data_model_id == model.id,
                    LogicalEntity.external_key.in_(
                        [
                            _external_key("entity", definition.code, item.code)
                            for item in definition.entities
                        ]
                    ),
                )
            )
            or 0
        )
        attribute_count = (
            db.scalar(
                select(func.count(LogicalAttribute.id))
                .join(
                    LogicalEntity,
                    LogicalEntity.id == LogicalAttribute.logical_entity_id,
                )
                .where(
                    LogicalEntity.id.in_(model_entity_ids),
                    LogicalAttribute.external_key.in_(attribute_keys),
                )
            )
            or 0
        )
        expected_attributes = sum(len(item.attributes) for item in definition.entities)
        if entity_count == 0 or attribute_count < 2 * entity_count:
            raise RuntimeError(
                f"Logical Data Model {definition.code!r} did not meet the minimum "
                "entity and attribute counts."
            )
        if (
            entity_count != len(definition.entities)
            or attribute_count != expected_attributes
        ):
            raise RuntimeError(
                f"Seed-owned counts for {definition.code!r} differ from its "
                "deterministic definitions."
            )
        model_counts.append(
            ModelSeedCount(
                code=definition.code,
                entities=int(entity_count),
                attributes=int(attribute_count),
            )
        )
    if (
        sum(item.entities for item in model_counts) < 32
        or sum(item.attributes for item in model_counts) < 192
    ):
        raise RuntimeError("The Logical Data Model demo portfolio is incomplete.")
    if len(models) != len(MODELS) or len(entities) < 32 or len(attributes) < 192:
        raise RuntimeError(
            "Resolved Logical Data Model seed identities are incomplete."
        )
    return tuple(model_counts)


def seed(db: Session) -> SeedResult:
    """Create missing deterministic records in one additive transaction."""
    validate_definitions()
    counts = defaultdict(int)
    models: dict[str, LogicalDataModel] = {}
    types: dict[tuple[str, str], LogicalDataType] = {}
    entities: dict[tuple[str, str], LogicalEntity] = {}
    attributes: dict[tuple[str, str, str], LogicalAttribute] = {}

    with db.begin():
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        for definition in MODELS:
            model, created = _resolve_model(db, definition)
            models[definition.code] = model
            counts["models_created"] += int(created)
            logger.info("Logical demo model ready: %s", definition.code)

        for definition in MODELS:
            model = models[definition.code]
            type_definitions = {item.code: item for item in definition.types}
            for type_definition in definition.types:
                data_type, created = _resolve_type(
                    db, model.id, definition.code, type_definition
                )
                types[(definition.code, type_definition.code)] = data_type
                counts["data_types_created"] += int(created)
            db.flush()

            for entity_ordinal, entity_definition in enumerate(definition.entities):
                entity, created = _resolve_entity(
                    db,
                    model.id,
                    definition.code,
                    entity_definition,
                    entity_ordinal,
                )
                entities[(definition.code, entity_definition.code)] = entity
                counts["entities_created"] += int(created)
                db.flush()
                for ordinal, attribute_definition in enumerate(
                    entity_definition.attributes
                ):
                    data_type = types.get(
                        (definition.code, attribute_definition.type_code)
                    )
                    if (
                        data_type is None
                        or attribute_definition.type_code not in type_definitions
                    ):
                        raise RuntimeError(
                            f"Missing same-model Logical Data Type "
                            f"{attribute_definition.type_code!r} for "
                            f"{definition.code}.{entity_definition.code}."
                        )
                    attribute, created = _resolve_attribute(
                        db,
                        entity,
                        definition.code,
                        entity_definition,
                        attribute_definition,
                        data_type,
                        ordinal,
                    )
                    attributes[
                        (
                            definition.code,
                            entity_definition.code,
                            attribute_definition.code,
                        )
                    ] = attribute
                    counts["attributes_created"] += int(created)
            db.flush()

        for definition in LOGICAL_RELATIONSHIPS:
            model = models[definition.model_code]
            source = entities[(definition.model_code, definition.source_entity_code)]
            target = entities[
                (definition.target_model_code, definition.target_entity_code)
            ]
            _, created = _resolve_logical_relationship(
                db, model, source, target, definition, attributes
            )
            counts["logical_relationships_created"] += int(created)
        db.flush()

        for definition in MODEL_RELATIONSHIPS:
            _, created = _resolve_model_relationship(
                db,
                models[definition.source_model_code],
                models[definition.target_model_code],
                definition.relationship_type,
                definition.description,
            )
            counts["model_relationships_created"] += int(created)
        db.flush()

        (
            counts["entity_mappings_created"],
            counts["attribute_mappings_created"],
            counts["physical_mappings_unavailable"],
        ) = _seed_physical_mappings(db, entities, attributes)
        db.flush()
        model_counts = _validate_persisted_portfolio(db, models, entities, attributes)
        for item in model_counts:
            logger.info(
                "Logical demo model counts code=%s entities=%s attributes=%s",
                item.code,
                item.entities,
                item.attributes,
            )
        logger.info(
            "Logical demo seed complete models=%s entities=%s attributes=%s",
            len(model_counts),
            sum(item.entities for item in model_counts),
            sum(item.attributes for item in model_counts),
        )

    return SeedResult(
        models_created=counts["models_created"],
        data_types_created=counts["data_types_created"],
        entities_created=counts["entities_created"],
        attributes_created=counts["attributes_created"],
        logical_relationships_created=counts["logical_relationships_created"],
        model_relationships_created=counts["model_relationships_created"],
        entity_mappings_created=counts["entity_mappings_created"],
        attribute_mappings_created=counts["attribute_mappings_created"],
        physical_mappings_unavailable=counts["physical_mappings_unavailable"],
        model_counts=model_counts,
    )


def main() -> None:
    """Require the standard development-database acknowledgement before writing."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-name",
        required=True,
        help="acknowledge the exact configured database",
    )
    parser.add_argument("--confirm", action="store_true", help="write the demo data")
    args = parser.parse_args()
    if application_environment() == "PRODUCTION":
        raise SystemExit("Logical Data Model demo seed cannot run in production.")
    database_name = engine.url.database
    if not database_name or args.database_name != database_name:
        raise SystemExit("The acknowledged database must match DB_NAME.")
    if not args.confirm:
        raise SystemExit(f"Would seed {database_name!r}. Re-run with --confirm.")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        with SessionLocal() as db:
            result = seed(db)
    except (RuntimeError, ValueError, IntegrityError) as error:
        raise SystemExit(f"Logical Data Model demo seed stopped: {error}") from None
    print(json.dumps(asdict(result), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
