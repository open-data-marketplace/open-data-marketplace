export interface RuntimeLineageOutcome {
  status?: "disabled" | "success" | "partial" | "unsupported" | "unavailable" | "permission_denied" | "cancelled" | "error"
  provider?: string
  label?: string
  complete?: boolean
  observations_fetched?: number
  observations_deduplicated?: number
  relationships_created?: number
  relationships_refreshed?: number
  unresolved_endpoints?: number
  excluded_endpoints?: number
  external_endpoints?: number
  unsupported_capability?: number
  errors?: number
  diagnostics?: string[]
  scope_limited?: boolean
  window_start?: string | null
  window_end?: string | null
}
