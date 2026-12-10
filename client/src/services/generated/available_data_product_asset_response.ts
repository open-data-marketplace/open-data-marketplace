export interface AvailableDataProductAssetResponse {
  bundle_location?: string[] | null
  marker_files?: string[] | null
  assigned_product_family_id?: number | null
  source_system_type?: string | null
  data_domain_id?: number | null
  assignment_mode?: string
  filter_group_id?: number | null
  filter_group_policy_id?: number | null
  filter_group_rule_index?: number | null
  effective_data_domain_id?: number | null
  resolved_domain_kind?: string
  assignment_origin?: string
  assignment_policy_id?: number | null
  assignment_rule_id?: number | null
  assignment_resolved_at?: string | null
  discovery_container_id?: number | null
  scan_eligible?: boolean
  id: number
  asset_type_id: number
  name: string
  display_name: string | null
  description: string | null
  status: "active" | "deprecated" | "archived" | "missing"
  origin: "manual" | "discovered"
  source_system_id: number | null
  data_owner_id?: number | null
  data_owner_since?: string | null
  external_id: string | null
  external_qualified_name: string | null
  external_url: string | null
  metadata_json: Record<string, unknown> | null
  created_at: string
  updated_at: string
  first_discovered_at: string | null
  last_seen_at: string | null
  metadata_updated_at: string | null
  asset_type_name: string
  source_system_name: string | null
  assigned_data_product_id?: number | null
  membership_allowed?: boolean | null
  assigned_data_product_name?: string | null
}
