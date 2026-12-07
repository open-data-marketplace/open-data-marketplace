import type { LogicalDiagramCardinality } from './logical_diagram_cardinality'
import type { LogicalDiagramAttributeReference } from './logical_diagram_attribute_reference'

export interface LogicalDiagramEdge {
  id: string
  logical_relationship_id: number
  label: string
  inverse_label: string | null
  definition: string | null
  source_node_id: string
  target_node_id: string
  source_handle: string | null
  target_handle: string | null
  source_cardinality: LogicalDiagramCardinality | null
  target_cardinality: LogicalDiagramCardinality | null
  is_identifying: boolean
  source_attribute: LogicalDiagramAttributeReference | null
  target_attribute: LogicalDiagramAttributeReference | null
  attribute_pair_ordinal: number | null
}
