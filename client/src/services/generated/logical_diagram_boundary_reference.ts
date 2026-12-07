import type { LogicalDiagramBoundaryEndpoint } from './logical_diagram_boundary_endpoint'
import type { LogicalDiagramCardinality } from './logical_diagram_cardinality'

export interface LogicalDiagramBoundaryReference {
  id: string
  logical_relationship_id: number
  label: string
  inverse_label: string | null
  internal_node_id: string
  external_endpoint_role: "source" | "target"
  external_endpoint: LogicalDiagramBoundaryEndpoint
  source_cardinality: LogicalDiagramCardinality | null
  target_cardinality: LogicalDiagramCardinality | null
  is_identifying: boolean
}
