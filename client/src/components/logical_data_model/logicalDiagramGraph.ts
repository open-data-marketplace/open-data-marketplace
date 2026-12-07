import type { Edge, Node } from '@vue-flow/core'
import type { LogicalDataModelDiagram } from '../../services/generated/logical_data_model_diagram'
import type { LogicalDiagramNode } from '../../services/generated/logical_diagram_node'
import type { LogicalDiagramEdge } from '../../services/generated/logical_diagram_edge'
import type { LogicalDiagramCardinality } from '../../services/generated/logical_diagram_cardinality'

export interface DiagramPoint {
  x: number
  y: number
}
export interface DiagramPort extends DiagramPoint {
  id: string
  semanticId: string | null
  role: 'source' | 'target'
  side: 'left' | 'right'
}
export interface DiagramGeometry {
  width: number
  height: number
  ports: DiagramPort[]
}
export interface DiagramNodeData {
  entity: LogicalDiagramNode
  external: boolean
  ports: DiagramPort[]
  highlightedHandles: string[]
  measure?: (id: string, geometry: DiagramGeometry) => void
}
export interface DiagramEdgeData {
  relationship: LogicalDiagramEdge
  showLabel: boolean
  highlighted: boolean
  points: DiagramPoint[]
  labelPosition?: DiagramPoint
  select?: (relationshipId: number | null) => void
}
export type DiagramNode = Node<DiagramNodeData> & { data: DiagramNodeData }
export type DiagramEdge = Edge<DiagramEdgeData> & { data: DiagramEdgeData }
export interface DiagramGraph {
  nodes: DiagramNode[]
  edges: DiagramEdge[]
}

export function cardinalityLabel(value: LogicalDiagramCardinality | null): string | null {
  switch (value?.value) {
    case 'EXACTLY_ONE':
      return '1'
    case 'ZERO_OR_ONE':
      return '0..1'
    case 'ZERO_OR_MANY':
      return '0..N'
    case 'ONE_OR_MANY':
      return '1..N'
    case 'MANY':
      return 'N'
    default:
      return null
  }
}

export function diagramHandleId(semanticId: string | null, role: 'source' | 'target'): string {
  return `${semanticId ?? 'entity-level'}:${role}:${role === 'source' ? 'right' : 'left'}`
}

export function buildLogicalDiagramGraph(diagram: LogicalDataModelDiagram): DiagramGraph {
  const nodeById = new Map<string, DiagramNode>()
  const allAttributeIds = new Set<number>()
  for (const entity of diagram.nodes) {
    if (nodeById.has(entity.id))
      throw new Error('The diagram contains duplicate Entity identities.')
    const handles = new Set<string>()
    for (const attribute of entity.attributes) {
      if (handles.has(attribute.handle_id) || allAttributeIds.has(attribute.id))
        throw new Error('The diagram contains duplicate Attribute identities.')
      handles.add(attribute.handle_id)
      allAttributeIds.add(attribute.id)
    }
    nodeById.set(entity.id, {
      id: entity.id,
      type: 'logicalEntity',
      position: { x: 0, y: 0 },
      draggable: true,
      connectable: false,
      data: {
        entity,
        external: entity.logical_data_model_id !== diagram.model.id,
        ports: [],
        highlightedHandles: [],
      },
    })
  }
  const edgeIds = new Set<string>()
  const labeledRelationships = new Set<number>()
  const edges = diagram.edges.map((relationship): DiagramEdge => {
    if (edgeIds.has(relationship.id))
      throw new Error('The diagram contains duplicate relationships.')
    edgeIds.add(relationship.id)
    const endpoints = [
      {
        nodeId: relationship.source_node_id,
        handle: relationship.source_handle,
        attribute: relationship.source_attribute,
        role: 'source',
      },
      {
        nodeId: relationship.target_node_id,
        handle: relationship.target_handle,
        attribute: relationship.target_attribute,
        role: 'target',
      },
    ] as const
    if ((relationship.source_handle === null) !== (relationship.target_handle === null))
      throw new Error('A relationship has an incomplete Attribute mapping.')
    for (const endpoint of endpoints) {
      const node = nodeById.get(endpoint.nodeId)
      if (!node) throw new Error('A relationship refers to an Entity missing from the diagram.')
      const attribute = node.data.entity.attributes.find(
        (item) => item.handle_id === endpoint.handle,
      )
      if (endpoint.handle !== null && (!attribute || attribute.id !== endpoint.attribute?.id))
        throw new Error('A relationship Attribute endpoint does not belong to its Entity.')
      if (endpoint.handle === null && endpoint.attribute !== null)
        throw new Error('A relationship Attribute mapping is missing its row handle.')
      const id = diagramHandleId(endpoint.handle, endpoint.role)
      if (!node.data.ports.some((port) => port.id === id))
        node.data.ports.push({
          id,
          semanticId: endpoint.handle,
          role: endpoint.role,
          side: endpoint.role === 'source' ? 'right' : 'left',
          x: 0,
          y: 0,
        })
    }
    const showLabel = !labeledRelationships.has(relationship.logical_relationship_id)
    labeledRelationships.add(relationship.logical_relationship_id)
    return {
      id: relationship.id,
      source: relationship.source_node_id,
      target: relationship.target_node_id,
      sourceHandle: diagramHandleId(relationship.source_handle, 'source'),
      targetHandle: diagramHandleId(relationship.target_handle, 'target'),
      type: 'logicalRelationship',
      updatable: false,
      deletable: false,
      data: { relationship, showLabel, highlighted: false, points: [] },
    }
  })
  return { nodes: [...nodeById.values()], edges }
}

export function highlightRelationship(
  graph: DiagramGraph,
  relationshipId: number | null,
): DiagramGraph {
  // Composite pairs share one selection while retaining their distinct row endpoints.
  const highlighted = graph.edges.filter(
    (edge) => edge.data.relationship.logical_relationship_id === relationshipId,
  )
  return {
    nodes: graph.nodes.map((node) => ({
      ...node,
      data: {
        ...node.data,
        highlightedHandles: highlighted.flatMap((edge) => [
          ...(edge.source === node.id && edge.data.relationship.source_handle
            ? [edge.data.relationship.source_handle]
            : []),
          ...(edge.target === node.id && edge.data.relationship.target_handle
            ? [edge.data.relationship.target_handle]
            : []),
        ]),
      },
    })),
    edges: graph.edges.map((edge) => ({
      ...edge,
      selected: edge.data.relationship.logical_relationship_id === relationshipId,
      data: {
        ...edge.data,
        highlighted: edge.data.relationship.logical_relationship_id === relationshipId,
      },
    })),
  }
}
