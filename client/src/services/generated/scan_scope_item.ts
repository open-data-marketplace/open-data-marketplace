export interface ScanScopeItem {
  source_system_id: number
  source_system_name: string
  catalog_id: number
  catalog_name: string
  qualified_name: string
  effective_domain_id: number
  scan_eligible?: true
  source_policy_id: number
  source_policy_version: number
  group_policy_id?: number | null
  group_policy_version?: number | null
  scope_revision: string
  last_observed_at: string
  live_existence_verified?: false
}
