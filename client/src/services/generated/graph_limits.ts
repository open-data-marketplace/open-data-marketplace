export interface GraphLimits {
  depth: number
  node_limit: number
  edge_limit: number
  direction: "incoming" | "outgoing" | "both"
  relationship_type_ids: number[]
}
