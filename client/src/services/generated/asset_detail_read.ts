import type { AssetTypeSummary } from './asset_type_summary'
import type { SourceSystemSummary } from './source_system_summary'
import type { AssetAttributes } from './asset_attributes'
import type { AssetRelationshipGroups } from './asset_relationship_groups'
import type { AssetDataProductSummary } from './asset_data_product_summary'
import type { AssetOwnership } from './asset_ownership'
import type { AssetHierarchyNode } from './asset_hierarchy_node'

export interface AssetDetailRead {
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
  asset_type: AssetTypeSummary
  source_system?: SourceSystemSummary | null
  attributes: AssetAttributes
  relationships?: AssetRelationshipGroups | null
  data_product?: AssetDataProductSummary | null
  data_products?: AssetDataProductSummary[]
  ownership?: AssetOwnership
  hierarchy?: AssetHierarchyNode[]
}
