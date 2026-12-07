import type { LogicalDiagramModel } from './logical_diagram_model'
import type { LogicalDiagramNode } from './logical_diagram_node'
import type { LogicalDiagramEdge } from './logical_diagram_edge'
import type { LogicalDiagramBoundaryReference } from './logical_diagram_boundary_reference'
import type { LogicalDiagramCompleteness } from './logical_diagram_completeness'
import type { LogicalDiagramCapabilities } from './logical_diagram_capabilities'
import type { LogicalDiagramSummary } from './logical_diagram_summary'

export interface LogicalDataModelDiagram {
  model: LogicalDiagramModel
  scope: "model" | "one_hop"
  nodes: LogicalDiagramNode[]
  edges: LogicalDiagramEdge[]
  boundary_references: LogicalDiagramBoundaryReference[]
  related_models: LogicalDiagramModel[]
  completeness: LogicalDiagramCompleteness
  capabilities: LogicalDiagramCapabilities
  summary: LogicalDiagramSummary
}
