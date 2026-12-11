"""Capture catalogue evidence while a Product submission is still locked."""

from collections import defaultdict
from datetime import UTC, datetime

from pydantic import JsonValue, TypeAdapter
from pydantic_core import to_jsonable_python
from sqlalchemy import ColumnElement, Integer, any_, bindparam, func, or_, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session, aliased, joinedload

from app.assets.attribute_values import read_value
from app.assets.default_metamodel import CONTAINS_CODE, DATA_FLOW_CODE
from app.assets.history_policy import structural_metadata
from app.assets.model import (
    Asset,
    AssetAttributeType,
    AssetAttributeValue,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.authorization.principal import (
    AgentPrincipal,
    ApplicationPrincipal,
    PublicationPrincipal,
)
from app.business_terms.asset_mapping import BusinessTermAssetMapping
from app.business_terms.models.term import BusinessTerm
from app.data_products.model import (
    DataProduct,
    DataProductAsset,
    DataProductBusinessTerm,
    DataProductUseCase,
)
from app.data_products.release_compatibility import (
    SCHEMA_ATTRIBUTES,
    SCHEMA_METADATA,
    connector_schema_facts,
)
from app.data_quality.model import (
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.glossaries.model import Glossary
from app.glossaries.repository import public_visibility_clause
from app.logical_data_models.model import (
    BusinessAttributeLogicalAttributeMapping,
    BusinessObjectLogicalEntityMapping,
    LogicalAttribute,
    LogicalAttributeAssetMapping,
    LogicalDataModel,
    LogicalEntity,
    LogicalEntityAssetMapping,
)
from app.source_systems.lineage_model import SourceLineageObservation
from app.use_cases.model import UseCase

JSON_OBJECT = TypeAdapter(dict[str, JsonValue])


def public_term_evidence(domain_id: int | None = None) -> ColumnElement[bool]:
    # Product reviews have a broader audience than private Glossaries, regardless of who submitted them.
    canonical = aliased(BusinessTerm)
    source_glossary = aliased(Glossary)
    source_public = (
        select(source_glossary.id)
        .join(canonical, canonical.glossary_id == source_glossary.id)
        .where(
            canonical.id == BusinessTerm.referenced_business_concept_id,
            source_glossary.status == "public",
            *(
                [source_glossary.domain_id == domain_id]
                if domain_id is not None
                else []
            ),
        )
        .exists()
    )
    return (
        select(Glossary.id)
        .where(
            Glossary.id == BusinessTerm.glossary_id,
            public_visibility_clause(),
            BusinessTerm.status == "published",
            BusinessTerm.archived.is_(False),
            *([Glossary.domain_id == domain_id] if domain_id is not None else []),
            or_(BusinessTerm.referenced_business_concept_id.is_(None), source_public),
        )
        .exists()
    )


def record(record_type: str, identity: int, **fields: object) -> dict[str, JsonValue]:
    # Give the model stable catalogue references without sending arbitrary ORM or provider payloads.
    return JSON_OBJECT.validate_python(
        to_jsonable_python(
            {"ref": f"{record_type}:{identity}", "id": identity, **fields}
        )
    )


def asset_record(asset: Asset) -> dict[str, JsonValue]:
    # A qualified locator and source identity let the reviewer distinguish similarly named Assets.
    return record(
        "asset",
        asset.id,
        name=asset.name,
        description=asset.description,
        type=asset.asset_type.code,
        qualified_name=asset.external_qualified_name,
        source_system_id=asset.source_system_id,
        origin=asset.origin,
        status=asset.status,
    )


def term_record(term: BusinessTerm) -> dict[str, JsonValue]:
    # Resolve imported concepts through the catalogue's effective definition.
    return record(
        "business_term",
        term.id,
        name=term.name,
        definition=term.definition,
        kind=term.kind,
        status=term.status,
        glossary_id=term.glossary_id,
        source_glossary_id=term.effective_concept.glossary_id,
        archived=term.archived,
    )


def physical_schema(
    db: Session, linked: list[Asset]
) -> tuple[list[dict[str, JsonValue]], set[int]]:
    # Expand every linked Table or View to all retained direct Columns.
    table_ids = [
        asset.id for asset in linked if asset.asset_type.code in {"table", "view"}
    ]
    columns: dict[int, list[int]] = defaultdict(list)
    assets = {asset.id: asset for asset in linked}
    for parent_id, child in db.execute(
        select(AssetRelationship.source_asset_id, Asset)
        .join(Asset, Asset.id == AssetRelationship.target_asset_id)
        .join(AssetType, Asset.asset_type_id == AssetType.id)
        .join(
            AssetRelationshipType,
            AssetRelationshipType.id == AssetRelationship.relationship_type_id,
        )
        .where(
            AssetRelationship.source_asset_id.in_(table_ids),
            AssetRelationshipType.code == CONTAINS_CODE,
            AssetType.code == "column",
        )
        .options(joinedload(Asset.asset_type))
        .order_by(Asset.id)
    ):
        columns[parent_id].append(child.id)
        assets[child.id] = child

    # Preserve both curated and discovered facts so conflicting key definitions stay visible.
    attributes: dict[tuple[int, str], list[AssetAttributeValue]] = defaultdict(list)
    definitions: dict[tuple[int, str], AssetAttributeType] = {}
    for definition, value in db.execute(
        select(AssetAttributeType, AssetAttributeValue)
        .join(
            AssetAttributeValue,
            AssetAttributeValue.attribute_type_id == AssetAttributeType.id,
        )
        .where(
            AssetAttributeValue.asset_id.in_(assets),
            AssetAttributeType.code.in_(SCHEMA_ATTRIBUTES | SCHEMA_METADATA),
        )
        .order_by(AssetAttributeValue.position)
    ):
        attributes[value.asset_id, definition.code].append(value)
        definitions[value.asset_id, definition.code] = definition
    facts: dict[int, dict[str, JsonValue]] = defaultdict(dict)
    for (asset_id, code), values in attributes.items():
        definition = definitions[asset_id, code]
        facts[asset_id][code] = read_value(
            definition.data_type, definition.is_multi_value, values
        )
    schema = []
    for asset in assets.values():
        metadata = asset.metadata_json or {}
        observed = connector_schema_facts(metadata, asset.asset_type.code)
        schema.append(
            {
                **asset_record(asset),
                "column_ids": columns[asset.id],
                "curated_schema": structural_metadata(facts[asset.id]),
                "observed_schema": structural_metadata({**metadata, **observed}),
            }
        )
    return schema, set(assets)


def quality_evidence(db: Session, asset_ids: set[int]) -> dict[str, JsonValue]:
    # Include recent archived observations alongside the current Result for each active Check.
    checks = list(
        db.scalars(
            select(DataQualityCheck)
            .where(
                DataQualityCheck.asset_id.in_(asset_ids),
                DataQualityCheck.status == "active",
            )
            .order_by(DataQualityCheck.id)
        )
    )
    ranked = (
        select(
            DataQualityResult.id,
            func.row_number()
            .over(
                partition_by=DataQualityResult.check_id,
                order_by=(
                    DataQualityResult.executed_at.desc(),
                    DataQualityResult.id.desc(),
                ),
            )
            .label("position"),
        )
        .where(DataQualityResult.check_id.in_([check.id for check in checks]))
        .subquery()
    )
    results = db.execute(
        select(DataQualityResult, DataQualityExecution.execution_status)
        .join(ranked, ranked.c.id == DataQualityResult.id)
        .join(
            DataQualityExecution,
            DataQualityExecution.id == DataQualityResult.execution_id,
        )
        .where(
            (ranked.c.position <= 5) | (DataQualityResult.record_status == "current")
        )
        .order_by(DataQualityResult.check_id, ranked.c.position)
    )
    return {
        "checks": [
            record(
                "quality_check",
                check.id,
                asset_id=check.asset_id,
                name=check.name,
                description=check.description,
                check_type=check.check_type,
                severity=check.severity,
                expected_interval_hours=check.freshness_interval_hours,
            )
            for check in checks
        ],
        "results": [
            record(
                "quality_result",
                row.id,
                check_id=row.check_id,
                outcome=row.outcome,
                record_status=row.record_status,
                execution_status=execution_status,
                measured_value=row.measured_value,
                observed_at=row.executed_at,
                data_timestamp=row.data_timestamp,
            )
            for row, execution_status in results
        ],
        "history_scope": "Latest five observations per check plus the current Result",
    }


def linkage_evidence(
    db: Session, asset_ids: set[int], domain_id: int | None
) -> dict[str, JsonValue]:
    # A physical-to-logical mapping and a business mapping remain distinct evidence.
    entity_links = list(
        db.scalars(
            select(LogicalEntityAssetMapping).where(
                LogicalEntityAssetMapping.asset_id.in_(asset_ids)
            )
        )
    )
    attribute_links = list(
        db.scalars(
            select(LogicalAttributeAssetMapping).where(
                LogicalAttributeAssetMapping.asset_id.in_(asset_ids)
            )
        )
    )
    attributes = list(
        db.scalars(
            select(LogicalAttribute).where(
                LogicalAttribute.id.in_(
                    [link.logical_attribute_id for link in attribute_links]
                )
            )
        )
    )
    entities = list(
        db.scalars(
            select(LogicalEntity).where(
                LogicalEntity.id.in_(
                    {link.logical_entity_id for link in entity_links}
                    | {attribute.logical_entity_id for attribute in attributes}
                )
            )
        )
    )
    objects = db.execute(
        select(BusinessObjectLogicalEntityMapping, BusinessTerm)
        .join(BusinessTerm)
        .where(public_term_evidence(domain_id))
        .where(
            BusinessObjectLogicalEntityMapping.logical_entity_id.in_(
                [entity.id for entity in entities]
            )
        )
    )
    business_attributes = db.execute(
        select(BusinessAttributeLogicalAttributeMapping, BusinessTerm)
        .join(BusinessTerm)
        .where(public_term_evidence(domain_id))
        .where(
            BusinessAttributeLogicalAttributeMapping.logical_attribute_id.in_(
                [attribute.id for attribute in attributes]
            )
        )
    )
    models = db.scalars(
        select(LogicalDataModel).where(
            LogicalDataModel.id.in_(
                [entity.logical_data_model_id for entity in entities]
            )
        )
    )
    return {
        "entity_assets": [
            record(
                "logical_entity_asset_mapping",
                link.id,
                entity_id=link.logical_entity_id,
                asset_id=link.asset_id,
                type=link.mapping_type,
                status=link.status,
            )
            for link in entity_links
        ],
        "attribute_assets": [
            record(
                "logical_attribute_asset_mapping",
                link.id,
                attribute_id=link.logical_attribute_id,
                asset_id=link.asset_id,
                type=link.mapping_type,
                status=link.status,
            )
            for link in attribute_links
        ],
        "entities": [
            record(
                "logical_entity",
                item.id,
                model_id=item.logical_data_model_id,
                name=item.name,
                definition=item.definition,
                status=item.status,
            )
            for item in entities
        ],
        "attributes": [
            record(
                "logical_attribute",
                item.id,
                entity_id=item.logical_entity_id,
                name=item.name,
                definition=item.definition,
                data_type=item.data_type,
                primary_identifier=item.is_primary_identifier,
                foreign_identifier=item.is_foreign_identifier,
                status=item.status,
            )
            for item in attributes
        ],
        "models": [
            record(
                "logical_data_model",
                item.id,
                name=item.name,
                version=item.version,
                status=item.status,
            )
            for item in models
        ],
        "business_objects": [
            record(
                "business_object_logical_entity_mapping",
                link.id,
                entity_id=link.logical_entity_id,
                business_term=term_record(term),
                type=link.mapping_type,
                status=link.status,
            )
            for link, term in objects
        ],
        "business_attributes": [
            record(
                "business_attribute_logical_attribute_mapping",
                link.id,
                attribute_id=link.logical_attribute_id,
                business_term=term_record(term),
                type=link.mapping_type,
                status=link.status,
            )
            for link, term in business_attributes
        ],
    }


def lineage_evidence(db: Session, asset_ids: set[int]) -> dict[str, JsonValue]:
    # Follow explicit upstream Data Flow edges and report a bounded frontier as partial evidence.
    seen = set(asset_ids)
    frontier = seen.copy()
    edges: dict[int, AssetRelationship] = {}
    for _ in range(10):
        if not frontier:
            break
        upstream = list(
            db.scalars(
                select(AssetRelationship)
                .join(AssetRelationshipType)
                .where(
                    AssetRelationship.target_asset_id.in_(frontier),
                    AssetRelationshipType.code == DATA_FLOW_CODE,
                )
            )
        )
        edges.update((edge.id, edge) for edge in upstream)
        frontier = {edge.source_asset_id for edge in upstream} - seen
        seen.update(frontier)
    observations = db.scalars(
        select(SourceLineageObservation).where(
            SourceLineageObservation.relationship_id.in_(edges)
        )
    )
    nodes = db.scalars(
        select(Asset).where(Asset.id.in_(seen)).options(joinedload(Asset.asset_type))
    )
    return {
        "retrieval_status": "partial" if frontier else "complete",
        "unexplored_asset_ids": [asset_id for asset_id in sorted(frontier)],
        "nodes": [asset_record(node) for node in nodes],
        "edges": [
            record(
                "asset_relationship",
                edge.id,
                upstream_asset_id=edge.source_asset_id,
                downstream_asset_id=edge.target_asset_id,
            )
            for edge in edges.values()
        ],
        "observations": [
            record(
                "source_lineage_observation",
                item.id,
                relationship_id=item.relationship_id,
                provider=item.provider,
                coverage=item.coverage,
                evidence=item.evidence,
                last_seen_at=item.last_seen_at,
            )
            for item in observations
        ],
    }


def capture_evidence(
    product: DataProduct, db: Session, actor: PublicationPrincipal
) -> dict[str, JsonValue]:
    # Freeze the proposed membership and all five evidence sets before the queue becomes visible.
    # Machine publishers cannot spend generation capacity to inspect public Terms in other Data Domains.
    domain_id = (
        actor.domain_id
        if isinstance(actor, (AgentPrincipal, ApplicationPrincipal))
        else None
    )
    linked = list(
        db.scalars(
            select(Asset)
            .join(DataProductAsset, DataProductAsset.asset_id == Asset.id)
            .where(DataProductAsset.data_product_id == product.id)
            .options(joinedload(Asset.asset_type))
            .order_by(Asset.id)
        )
    )
    schema, asset_ids = physical_schema(db, linked)
    # Explicit catalogue relationships complement the declared schema facts.
    relationships = db.execute(
        select(AssetRelationship, AssetRelationshipType.code)
        .join(AssetRelationshipType)
        .where(
            AssetRelationship.source_asset_id.in_(asset_ids),
            AssetRelationship.target_asset_id.in_(asset_ids),
            AssetRelationshipType.code.not_in([CONTAINS_CODE, DATA_FLOW_CODE]),
        )
        .order_by(AssetRelationship.id)
    )
    asset_fields: list[JsonValue] = [
        {
            key: item[key]
            for key in ("id", "ref", "name", "description", "type", "column_ids")
        }
        for item in schema
    ]
    product_terms = db.scalars(
        select(BusinessTerm)
        .where(public_term_evidence(domain_id))
        .join(DataProductBusinessTerm)
        .where(
            DataProductBusinessTerm.data_product_id == product.id,
            DataProductBusinessTerm.state == "published",
        )
    )
    asset_terms = db.execute(
        select(BusinessTermAssetMapping.asset_id, BusinessTerm)
        .join(BusinessTerm)
        .where(public_term_evidence(domain_id))
        .where(
            BusinessTermAssetMapping.asset_id.in_(asset_ids),
        )
    )
    use_cases = db.scalars(
        select(UseCase)
        .join(DataProductUseCase)
        .where(DataProductUseCase.data_product_id == product.id)
    )
    evidence = {
        "snapshot_at": datetime.now(UTC).isoformat(),
        "product": record(
            "data_product",
            product.id,
            name=product.name,
            definition=product.definition,
            status=product.status,
            type=product.type,
            domain_id=product.domain_id,
            owner_id=product.data_product_owner_id,
            update_frequency=product.update_frequency,
            revision=product.last_updated,
            published_version=product.current_published_version,
        ),
        "linked_assets": [
            {
                "role": "output"
                if product.current_published_version
                else "proposed_output",
                **asset_record(asset),
            }
            for asset in linked
        ],
        "business_context": {
            "retrieval_status": "complete",
            "product_terms": [term_record(term) for term in product_terms],
            "asset_terms": [
                {"asset_id": asset_id, **term_record(term)}
                for asset_id, term in asset_terms
            ],
            "use_cases": [
                record(
                    "use_case",
                    item.id,
                    name=item.name,
                    description=item.description,
                    status=item.status,
                )
                for item in use_cases
            ],
            "asset_descriptions": asset_fields,
        },
        "data_quality": {
            "retrieval_status": "complete",
            "asset_scope": asset_fields,
            **quality_evidence(db, asset_ids),
        },
        "logical_model_business_layer": {
            "retrieval_status": "complete",
            "asset_scope": asset_fields,
            **linkage_evidence(db, asset_ids, domain_id),
        },
        "lineage": lineage_evidence(db, asset_ids),
        "physical_asset_structure": {
            "retrieval_status": "complete",
            "scope": "Retained linked Assets and their direct Columns; absent schema facts are unknown",
            "schema": [item for item in schema],
            "relationships": [
                record(
                    "asset_relationship",
                    edge.id,
                    type=kind,
                    source_asset_id=edge.source_asset_id,
                    target_asset_id=edge.target_asset_id,
                )
                for edge, kind in relationships
            ],
        },
    }

    # Retain visibility references so later privacy changes also protect queued work and saved narratives.
    glossary_ids: set[int] = set()

    def collect(value: JsonValue) -> None:
        # Only Business Term records carry a Glossary identity in review evidence.
        if isinstance(value, dict):
            for key in ("glossary_id", "source_glossary_id"):
                identity = value.get(key)
                if isinstance(identity, int):
                    glossary_ids.add(identity)
            for child in value.values():
                collect(child)
        elif isinstance(value, list):
            for child in value:
                collect(child)

    result = JSON_OBJECT.validate_python(evidence)
    collect(result)
    result["public_glossary_ids"] = [identity for identity in sorted(glossary_ids)]
    return result


def review_glossary_visibility(db: Session, snapshots: list[JsonValue]) -> list[bool]:
    # Recheck a whole review page in one query; missing policy metadata never authorizes a narrative.
    checked: list[set[int] | None] = []
    for identities in snapshots:
        if isinstance(identities, list) and all(
            type(item) is int for item in identities
        ):
            checked.append({item for item in identities if isinstance(item, int)})
        else:
            checked.append(None)
    all_ids = {identity for group in checked if group is not None for identity in group}
    public: set[int] = (
        set(
            db.scalars(
                select(Glossary.id).where(
                    Glossary.id
                    == any_(
                        bindparam(
                            "review_glossary_ids", list(all_ids), type_=ARRAY(Integer)
                        )
                    ),
                    public_visibility_clause(),
                )
            )
        )
        if all_ids
        else set()
    )
    return [item is not None and item <= public for item in checked]


def review_glossaries_public(db: Session, identities: JsonValue) -> bool:
    # Queued provider work uses the same visibility decision as saved review explanations.
    return review_glossary_visibility(db, [identities])[0]
