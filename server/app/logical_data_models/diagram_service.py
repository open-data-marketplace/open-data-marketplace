"""Build a bounded, published-only diagram projection from catalogue records."""

from collections import defaultdict
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, aliased

from app.logical_data_models.attribute_metadata import display_type as _display_type
from app.logical_data_models.model import (
    LogicalAttribute,
    LogicalDataModel,
    LogicalDataType,
    LogicalEntity,
    LogicalRelationship,
    LogicalRelationshipAttributePair,
    LogicalRelationshipCardinality,
)
from app.logical_data_models.schemas import (
    LogicalDataModelDiagram,
    LogicalDiagramAttribute,
    LogicalDiagramAttributeReference,
    LogicalDiagramBoundaryEndpoint,
    LogicalDiagramBoundaryReference,
    LogicalDiagramCapabilities,
    LogicalDiagramCardinality,
    LogicalDiagramCompleteness,
    LogicalDiagramCompletenessWarning,
    LogicalDiagramDataType,
    LogicalDiagramEdge,
    LogicalDiagramModel,
    LogicalDiagramNode,
    LogicalDiagramSummary,
)

MAX_DIAGRAM_NODES = 250
MAX_DIAGRAM_ATTRIBUTES = 5000
MAX_DIAGRAM_RELATIONSHIPS = 2000
MAX_DIAGRAM_EDGES = 2000

_CARDINALITY_RANGES: dict[
    LogicalRelationshipCardinality, tuple[int | None, int | None] | None
] = {
    "ZERO_OR_ONE": (0, 1),
    "EXACTLY_ONE": (1, 1),
    "ZERO_OR_MANY": (0, None),
    "ONE_OR_MANY": (1, None),
    "MANY": (None, None),
    "UNSPECIFIED": None,
}


def _diagram_too_large() -> HTTPException:
    return HTTPException(
        status_code=413,
        detail="Logical Data Model diagram exceeds the supported graph size.",
    )


def _cardinality(
    value: LogicalRelationshipCardinality,
) -> LogicalDiagramCardinality | None:
    bounds = _CARDINALITY_RANGES[value]
    if bounds is None:
        return None
    return LogicalDiagramCardinality(
        value=value,
        minimum=bounds[0],
        maximum=bounds[1],
        maximum_is_unbounded=value in {"ZERO_OR_MANY", "ONE_OR_MANY"},
    )


def _ordered_node_key(node: LogicalDiagramNode) -> tuple[object, ...]:
    # Keep model members first and make cross-model expansion stable across requests.
    return (
        node.logical_data_model_code,
        node.ordinal is None,
        node.ordinal if node.ordinal is not None else 0,
        node.name.casefold(),
        node.logical_entity_id,
    )


def get_logical_data_model_diagram(
    db: Session,
    model_id: int,
    *,
    include_external: bool,
    for_export: bool = False,
) -> LogicalDataModelDiagram:
    """Return one model or its one-hop published Entity relationship graph."""
    model = db.scalar(
        select(LogicalDataModel).where(
            LogicalDataModel.id == model_id,
            LogicalDataModel.status == "published",
        )
    )
    if model is None:
        raise HTTPException(status_code=404, detail="Logical Data Model not found")

    entity_rows = (
        db.execute(
            select(LogicalEntity)
            .where(
                LogicalEntity.logical_data_model_id == model_id,
                LogicalEntity.status == "published",
            )
            .order_by(
                LogicalEntity.ordinal.is_(None),
                LogicalEntity.ordinal,
                LogicalEntity.name,
                LogicalEntity.id,
            )
            .limit(MAX_DIAGRAM_NODES + 1)
        )
        .scalars()
        .all()
    )
    if len(entity_rows) > MAX_DIAGRAM_NODES:
        raise _diagram_too_large()
    internal_entities = {entity.id: entity for entity in entity_rows}
    internal_entity_ids = set(internal_entities)

    if internal_entity_ids:
        source_entity = aliased(LogicalEntity)
        target_entity = aliased(LogicalEntity)
        source_model = aliased(LogicalDataModel)
        target_model = aliased(LogicalDataModel)
        owner_model = aliased(LogicalDataModel)
        relationship_rows = db.execute(
            select(
                LogicalRelationship,
                source_entity,
                source_model,
                target_entity,
                target_model,
                owner_model,
            )
            .join(
                source_entity,
                source_entity.id == LogicalRelationship.source_entity_id,
            )
            .join(
                source_model,
                source_model.id == source_entity.logical_data_model_id,
            )
            .join(
                target_entity,
                target_entity.id == LogicalRelationship.target_entity_id,
            )
            .join(
                target_model,
                target_model.id == target_entity.logical_data_model_id,
            )
            .join(
                owner_model,
                owner_model.id == LogicalRelationship.logical_data_model_id,
            )
            .where(
                LogicalRelationship.status == "published",
                or_(
                    LogicalRelationship.source_entity_id.in_(internal_entity_ids),
                    LogicalRelationship.target_entity_id.in_(internal_entity_ids),
                ),
            )
            .order_by(LogicalRelationship.id)
            .limit(MAX_DIAGRAM_RELATIONSHIPS + 1)
        ).all()
    else:
        relationship_rows = []
    if len(relationship_rows) > MAX_DIAGRAM_RELATIONSHIPS:
        raise _diagram_too_large()

    warnings: dict[str, LogicalDiagramCompletenessWarning] = {}
    valid_relationships: list[
        tuple[
            LogicalRelationship,
            LogicalEntity,
            LogicalDataModel,
            LogicalEntity,
            LogicalDataModel,
        ]
    ] = []
    external_entities: dict[int, tuple[LogicalEntity, LogicalDataModel]] = {}
    related_models: dict[int, LogicalDataModel] = {}

    for (
        relationship,
        source,
        source_parent,
        target,
        target_parent,
        owner,
    ) in relationship_rows:
        if relationship.logical_data_model_id != source_parent.id:
            warnings.setdefault(
                "relationship_ownership_mismatch",
                LogicalDiagramCompletenessWarning(
                    code="relationship_ownership_mismatch",
                    message="Some published relationships have inconsistent ownership and were omitted.",
                ),
            )
            continue
        if (
            owner.status != "published"
            or source.status != "published"
            or source_parent.status != "published"
            or target.status != "published"
            or target_parent.status != "published"
        ):
            warnings.setdefault(
                "hidden_endpoint",
                LogicalDiagramCompletenessWarning(
                    code="hidden_endpoint",
                    message="Some published relationships refer to content outside the published diagram.",
                ),
            )
            continue

        valid_relationships.append(
            (relationship, source, source_parent, target, target_parent)
        )
        for endpoint, parent in ((source, source_parent), (target, target_parent)):
            if parent.id != model_id:
                external_entities[endpoint.id] = (endpoint, parent)
                related_models[parent.id] = parent

    if (
        include_external
        and len(internal_entities) + len(external_entities) > MAX_DIAGRAM_NODES
    ):
        raise _diagram_too_large()

    nodes_to_load = dict(internal_entities)
    if include_external:
        nodes_to_load.update(
            {
                entity_id: entity
                for entity_id, (entity, _parent) in external_entities.items()
            }
        )
    node_model: dict[int, LogicalDataModel] = {
        entity_id: model for entity_id in internal_entity_ids
    }
    if include_external:
        node_model.update(
            {
                entity_id: parent
                for entity_id, (_entity, parent) in external_entities.items()
            }
        )

    attributes_by_entity: dict[int, list[LogicalDiagramAttribute]] = defaultdict(list)
    model_attribute_count = 0
    if nodes_to_load:
        attribute_entity = aliased(LogicalEntity)
        logical_data_type = aliased(LogicalDataType)
        attribute_rows = db.execute(
            select(
                LogicalAttribute,
                logical_data_type.id,
                logical_data_type.name,
                logical_data_type.code,
                logical_data_type.base_data_type,
            )
            .join(
                attribute_entity,
                attribute_entity.id == LogicalAttribute.logical_entity_id,
            )
            .outerjoin(
                logical_data_type,
                and_(
                    logical_data_type.id == LogicalAttribute.logical_data_type_id,
                    logical_data_type.logical_data_model_id
                    == attribute_entity.logical_data_model_id,
                    logical_data_type.status == "published",
                ),
            )
            .where(
                LogicalAttribute.logical_entity_id.in_(nodes_to_load),
                LogicalAttribute.status == "published",
            )
            .order_by(
                LogicalAttribute.logical_entity_id,
                LogicalAttribute.ordinal.is_(None),
                LogicalAttribute.ordinal,
                LogicalAttribute.name,
                LogicalAttribute.id,
            )
            .limit(MAX_DIAGRAM_ATTRIBUTES + 1)
        ).all()
    else:
        attribute_rows = []
    if len(attribute_rows) > MAX_DIAGRAM_ATTRIBUTES:
        raise _diagram_too_large()

    for (
        attribute,
        data_type_id,
        data_type_name,
        data_type_code,
        base_data_type,
    ) in attribute_rows:
        logical_data_type = (
            LogicalDiagramDataType(
                id=data_type_id,
                name=data_type_name,
                code=data_type_code,
                base_data_type=base_data_type,
            )
            if data_type_id is not None
            else None
        )
        attributes_by_entity[attribute.logical_entity_id].append(
            LogicalDiagramAttribute(
                id=attribute.id,
                handle_id=f"attribute:{attribute.id}",
                name=attribute.name,
                code=attribute.code,
                definition=attribute.definition,
                ordinal=attribute.ordinal,
                data_type=attribute.data_type,
                display_type=_display_type(
                    attribute.data_type,
                    attribute.length,
                    attribute.precision,
                    attribute.scale,
                ),
                length=attribute.length,
                precision=attribute.precision,
                scale=attribute.scale,
                logical_data_type=logical_data_type,
                is_primary_identifier=attribute.is_primary_identifier,
                is_foreign_identifier=attribute.is_foreign_identifier,
                is_mandatory=attribute.is_mandatory,
                is_functionally_mandatory=attribute.is_functionally_mandatory,
                is_personal_data=attribute.is_personal_data,
                gdpr_rating=attribute.gdpr_rating,
            )
        )
        if attribute.logical_entity_id in internal_entity_ids:
            model_attribute_count += 1

    nodes = [
        LogicalDiagramNode(
            id=f"entity:{entity.id}",
            logical_entity_id=entity.id,
            logical_data_model_id=node_model[entity.id].id,
            logical_data_model_code=node_model[entity.id].code,
            logical_data_model_name=node_model[entity.id].name,
            name=entity.name,
            code=entity.code,
            definition=entity.definition,
            ordinal=entity.ordinal,
            attributes=attributes_by_entity[entity.id],
        )
        for entity in nodes_to_load.values()
    ]
    nodes.sort(key=_ordered_node_key)

    pair_relationship_ids = {
        relationship.id
        for relationship, source, _source_parent, target, _target_parent in valid_relationships
        if include_external
        or (
            source.logical_data_model_id == model_id
            and target.logical_data_model_id == model_id
        )
    }
    pair_rows = []
    if pair_relationship_ids:
        source_attribute = aliased(LogicalAttribute)
        target_attribute = aliased(LogicalAttribute)
        pair_rows = db.execute(
            select(
                LogicalRelationshipAttributePair,
                source_attribute,
                target_attribute,
            )
            .join(
                source_attribute,
                source_attribute.id
                == LogicalRelationshipAttributePair.source_attribute_id,
            )
            .join(
                target_attribute,
                target_attribute.id
                == LogicalRelationshipAttributePair.target_attribute_id,
            )
            .where(
                LogicalRelationshipAttributePair.relationship_id.in_(
                    pair_relationship_ids
                )
            )
            .order_by(
                LogicalRelationshipAttributePair.relationship_id,
                LogicalRelationshipAttributePair.ordinal.is_(None),
                LogicalRelationshipAttributePair.ordinal,
                LogicalRelationshipAttributePair.id,
            )
            .limit(MAX_DIAGRAM_EDGES + 1)
        ).all()
    if len(pair_rows) > MAX_DIAGRAM_EDGES:
        raise _diagram_too_large()

    pairs_by_relationship: dict[
        int,
        list[
            tuple[LogicalRelationshipAttributePair, LogicalAttribute, LogicalAttribute]
        ],
    ] = defaultdict(list)
    for pair, source_attr, target_attr in pair_rows:
        pairs_by_relationship[pair.relationship_id].append(
            (pair, source_attr, target_attr)
        )

    edges: list[LogicalDiagramEdge] = []
    boundary_references: list[LogicalDiagramBoundaryReference] = []
    for (
        relationship,
        source,
        _source_parent,
        target,
        _target_parent,
    ) in valid_relationships:
        source_is_internal = source.logical_data_model_id == model_id
        target_is_internal = target.logical_data_model_id == model_id
        is_boundary = source_is_internal != target_is_internal
        if is_boundary and not include_external:
            external_endpoint = target if source_is_internal else source
            external_model = (
                node_model.get(external_endpoint.id)
                or external_entities[external_endpoint.id][1]
            )
            boundary_references.append(
                LogicalDiagramBoundaryReference(
                    id=f"relationship:{relationship.id}:boundary",
                    logical_relationship_id=relationship.id,
                    label=relationship.name,
                    inverse_label=relationship.inverse_name,
                    internal_node_id=f"entity:{source.id if source_is_internal else target.id}",
                    external_endpoint_role="target" if source_is_internal else "source",
                    external_endpoint=LogicalDiagramBoundaryEndpoint(
                        logical_entity_id=external_endpoint.id,
                        logical_entity_name=external_endpoint.name,
                        logical_entity_code=external_endpoint.code,
                        logical_data_model_id=external_model.id,
                        logical_data_model_name=external_model.name,
                        logical_data_model_code=external_model.code,
                    ),
                    source_cardinality=_cardinality(relationship.source_cardinality),
                    target_cardinality=_cardinality(relationship.target_cardinality),
                    is_identifying=relationship.is_identifying,
                )
            )
            continue

        mapped_pairs = pairs_by_relationship.get(relationship.id, [])
        if for_export and any(
            pair.source_entity_id != source.id
            or pair.target_entity_id != target.id
            or source_attr.logical_entity_id != source.id
            or target_attr.logical_entity_id != target.id
            for pair, source_attr, target_attr in mapped_pairs
        ):
            raise HTTPException(
                409, "Logical Data Model has invalid Attribute mappings."
            )
        if for_export and any(
            source_attr.status != "published" or target_attr.status != "published"
            for _pair, source_attr, target_attr in mapped_pairs
        ):
            # Never turn the visible subset of a composite mapping into a different constraint.
            warnings.setdefault(
                "hidden_endpoint",
                LogicalDiagramCompletenessWarning(
                    code="hidden_endpoint",
                    message="Some relationships are outside the published export.",
                ),
            )
            continue
        if not mapped_pairs:
            edges.append(
                LogicalDiagramEdge(
                    id=f"relationship:{relationship.id}",
                    logical_relationship_id=relationship.id,
                    label=relationship.name,
                    inverse_label=relationship.inverse_name,
                    definition=relationship.definition,
                    source_node_id=f"entity:{source.id}",
                    target_node_id=f"entity:{target.id}",
                    source_handle=None,
                    target_handle=None,
                    source_cardinality=_cardinality(relationship.source_cardinality),
                    target_cardinality=_cardinality(relationship.target_cardinality),
                    is_identifying=relationship.is_identifying,
                    source_attribute=None,
                    target_attribute=None,
                    attribute_pair_ordinal=None,
                )
            )
            continue

        for pair, source_attr, target_attr in mapped_pairs:
            if (
                pair.source_entity_id != source.id
                or pair.target_entity_id != target.id
                or source_attr.logical_entity_id != source.id
                or target_attr.logical_entity_id != target.id
            ):
                warnings.setdefault(
                    "invalid_attribute_pair",
                    LogicalDiagramCompletenessWarning(
                        code="invalid_attribute_pair",
                        message="Some relationship Attribute mappings were inconsistent and were omitted.",
                    ),
                )
                continue
            if source_attr.status != "published" or target_attr.status != "published":
                warnings.setdefault(
                    "hidden_endpoint",
                    LogicalDiagramCompletenessWarning(
                        code="hidden_endpoint",
                        message="Some published relationships refer to content outside the published diagram.",
                    ),
                )
                continue
            edges.append(
                LogicalDiagramEdge(
                    id=f"relationship:{relationship.id}:pair:{pair.id}",
                    logical_relationship_id=relationship.id,
                    label=relationship.name,
                    inverse_label=relationship.inverse_name,
                    definition=relationship.definition,
                    source_node_id=f"entity:{source.id}",
                    target_node_id=f"entity:{target.id}",
                    source_handle=f"attribute:{source_attr.id}",
                    target_handle=f"attribute:{target_attr.id}",
                    source_cardinality=_cardinality(relationship.source_cardinality),
                    target_cardinality=_cardinality(relationship.target_cardinality),
                    is_identifying=relationship.is_identifying,
                    source_attribute=LogicalDiagramAttributeReference(
                        id=source_attr.id,
                        name=source_attr.name,
                        code=source_attr.code,
                    ),
                    target_attribute=LogicalDiagramAttributeReference(
                        id=target_attr.id,
                        name=target_attr.name,
                        code=target_attr.code,
                    ),
                    attribute_pair_ordinal=pair.ordinal,
                )
            )
    if len(edges) > MAX_DIAGRAM_EDGES:
        raise _diagram_too_large()

    related_model_schemas = sorted(
        (
            LogicalDiagramModel(
                id=external_model.id,
                name=external_model.name,
                code=external_model.code,
                description=external_model.description,
                version=external_model.version,
                status=external_model.status,
            )
            for external_model in related_models.values()
        ),
        key=lambda item: (item.code.casefold(), item.id),
    )
    boundary_references.sort(key=lambda item: item.logical_relationship_id)
    returned_attribute_count = sum(len(node.attributes) for node in nodes)
    scope: Literal["model", "one_hop"] = "one_hop" if include_external else "model"
    return LogicalDataModelDiagram(
        model=LogicalDiagramModel(
            id=model.id,
            name=model.name,
            code=model.code,
            description=model.description,
            version=model.version,
            status=model.status,
        ),
        scope=scope,
        nodes=nodes,
        edges=edges,
        boundary_references=boundary_references,
        related_models=related_model_schemas,
        completeness=LogicalDiagramCompleteness(
            is_complete=not warnings,
            scope=scope,
            warnings=list(warnings.values()),
        ),
        capabilities=LogicalDiagramCapabilities(
            supports_external_expansion=True,
            supports_attribute_relationships=True,
            supports_composite_relationships=True,
            supports_self_relationships=True,
        ),
        summary=LogicalDiagramSummary(
            model_entity_count=len(internal_entities),
            model_attribute_count=model_attribute_count,
            node_count=len(nodes),
            returned_attribute_count=returned_attribute_count,
            edge_count=len(edges),
            boundary_reference_count=len(boundary_references),
        ),
    )
