import type { GraphNode } from './graph_node'
import type { GraphEdge } from './graph_edge'
import type { GraphTruncation } from './graph_truncation'

export interface GlossaryGraphResponse {
  mode?: "glossary_model"
  glossary_id: number
  root_id?: null
  nodes: GraphNode[]
  edges: GraphEdge[]
  total_nodes: number
  total_edges: number
  page_size: number
  truncation: GraphTruncation
}
