import type { LineageRootAsset } from './lineage_root_asset'
import type { LineageNode } from './lineage_node'
import type { LineageEdge } from './lineage_edge'

export interface LineageGraphResponse {
  root_asset_id: number
  root_asset_type: string
  root_asset: LineageRootAsset
  level: "table" | "column"
  direction: "upstream" | "downstream" | "both"
  depth: number
  nodes: LineageNode[]
  edges: LineageEdge[]
  truncated: boolean
  scope_limited?: boolean
  scope_domain_id?: number | null
}
