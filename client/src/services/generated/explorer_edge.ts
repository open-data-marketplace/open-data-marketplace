export interface ExplorerEdge {
  id: string
  source: string
  target: string
  relationship: "imported_into" | "represented_by" | "implemented_by" | "column_of" | "included_in" | "consumed_by"
  evidence: string
}
