export interface GraphTruncation {
  truncated: boolean
  reasons: ("node_limit" | "edge_limit")[]
  next_cursor: string | null
}
