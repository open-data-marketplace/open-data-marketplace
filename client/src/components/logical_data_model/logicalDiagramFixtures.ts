import type { LogicalDataModelDiagram } from '../../services/generated/logical_data_model_diagram'
import type { LogicalDiagramAttribute } from '../../services/generated/logical_diagram_attribute'
import type { LogicalDiagramEdge } from '../../services/generated/logical_diagram_edge'

export function diagramAttribute(id: number, name = `Attribute ${id}`): LogicalDiagramAttribute {
  return {
    id,
    handle_id: `attribute:${id}`,
    name,
    code: `ATTRIBUTE_${id}`,
    definition: null,
    ordinal: id,
    data_type: 'UUID',
    display_type: 'UUID',
    length: null,
    precision: null,
    scale: null,
    logical_data_type: null,
    is_primary_identifier: id === 1,
    is_foreign_identifier: id === 2,
    is_mandatory: false,
    is_functionally_mandatory: false,
    is_personal_data: false,
    gdpr_rating: null,
  }
}

export function diagramRelationship(
  overrides: Partial<LogicalDiagramEdge> = {},
): LogicalDiagramEdge {
  return {
    id: 'relationship:1:pair:1',
    logical_relationship_id: 1,
    label: 'holds',
    inverse_label: null,
    definition: null,
    source_node_id: 'entity:1',
    target_node_id: 'entity:2',
    source_handle: 'attribute:1',
    target_handle: 'attribute:2',
    source_attribute: { id: 1, name: 'party_id', code: 'PARTY_ID' },
    target_attribute: { id: 2, name: 'policyholder_id', code: 'POLICYHOLDER_ID' },
    source_cardinality: {
      value: 'EXACTLY_ONE',
      minimum: 1,
      maximum: 1,
      maximum_is_unbounded: false,
    },
    target_cardinality: {
      value: 'ZERO_OR_MANY',
      minimum: 0,
      maximum: null,
      maximum_is_unbounded: true,
    },
    is_identifying: false,
    attribute_pair_ordinal: 0,
    ...overrides,
  }
}

export function diagramFixture(modelId = 7): LogicalDataModelDiagram {
  return {
    model: {
      id: modelId,
      name: `Policy model ${modelId}`,
      code: 'POLICY',
      description: null,
      version: '1.0',
      status: 'published',
    },
    scope: 'model',
    nodes: [
      {
        id: 'entity:1',
        logical_entity_id: 1,
        logical_data_model_id: modelId,
        logical_data_model_code: 'POLICY',
        logical_data_model_name: 'Policy',
        name: 'Party',
        code: 'PARTY',
        definition: null,
        ordinal: 0,
        attributes: [diagramAttribute(1, 'party_id'), diagramAttribute(3, 'country_code')],
      },
      {
        id: 'entity:2',
        logical_entity_id: 2,
        logical_data_model_id: modelId,
        logical_data_model_code: 'POLICY',
        logical_data_model_name: 'Policy',
        name: 'Policy',
        code: 'POLICY',
        definition: null,
        ordinal: 1,
        attributes: [diagramAttribute(2, 'policyholder_id'), diagramAttribute(4, 'policy_number')],
      },
    ],
    edges: [diagramRelationship()],
    boundary_references: [],
    related_models: [],
    completeness: { is_complete: true, scope: 'model', warnings: [] },
    capabilities: {
      supports_external_expansion: true,
      supports_attribute_relationships: true,
      supports_composite_relationships: true,
      supports_self_relationships: true,
    },
    summary: {
      model_entity_count: 2,
      model_attribute_count: 4,
      node_count: 2,
      returned_attribute_count: 4,
      edge_count: 1,
      boundary_reference_count: 0,
    },
  }
}
