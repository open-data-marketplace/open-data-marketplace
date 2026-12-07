import type { ExplorerNode } from './explorer_node'
import type { ExplorerEdge } from './explorer_edge'

export interface ExplorerGraph {
  root_id: string
  root_kind: "business_object" | "business_attribute" | "logical_entity" | "logical_attribute" | "data_product" | "use_case" | "asset"
  root_object_id: number
  nodes: ExplorerNode[]
  edges: ExplorerEdge[]
  counts: Record<string, number>
  counts_by_kind: Record<string, number>
  complete?: boolean
  scope?: string
  node_limit?: number
  edge_limit?: number
  warnings?: string[]
  lineage_view?: "local" | "cross_domain" | null
  selected_business_id?: string | null
}
