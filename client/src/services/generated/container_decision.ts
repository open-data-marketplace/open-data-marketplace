import type { Decision } from './decision'

export interface ContainerDecision {
  kind: "catalog" | "database" | "schema"
  name: string
  canonical_identity: string
  parent_identity?: string | null
  id: number
  external_id: string | null
  first_seen_at: string
  last_seen_at: string
  enumeration_complete: boolean
  catalog_only?: boolean
  discovery_run_id: number | null
  imported_asset_id: number | null
  parent_id: number | null
  children_count: number
  state: "included" | "excluded" | "pending" | "conflicting"
  newly_discovered: boolean
  pending_reason?: "review" | "enumeration" | null
  assignment_source: string
  decision: Decision
}
