export interface ReconciliationDecision {
  decision: "confirm_source_removal" | "retire_from_marketplace"
  evidence: string
  token: string
}
