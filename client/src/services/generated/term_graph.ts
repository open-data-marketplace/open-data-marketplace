import type { GraphNode } from './graph_node'
import type { GraphEdge } from './graph_edge'
import type { GraphLimits } from './graph_limits'
import type { GraphTruncation } from './graph_truncation'

export interface TermGraph {
  mode?: "term_neighborhood"
  root_id: number
  nodes: GraphNode[]
  edges: GraphEdge[]
  limits: GraphLimits
  truncation: GraphTruncation
}
