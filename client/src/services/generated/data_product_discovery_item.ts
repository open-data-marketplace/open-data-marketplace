import type { DataProductQualitySummary } from './data_product_quality_summary'
import type { ProductMajorSummary } from './product_major_summary'

export interface DataProductDiscoveryItem {
  data_format?: "structured" | "unstructured"
  name: string
  definition: string
  type: "source-system aligned" | "subject-oriented" | "use case-specific"
  update_frequency: "real-time" | "hourly" | "daily" | "weekly" | "monthly" | "one-off extract"
  data_product_owner_id: number
  domain_id: number
  certification_status: boolean
  icon: string
  status: "ideation" | "design" | "build" | "published" | "contained" | "retired"
  ownership_acknowledged: boolean
  pending_data_product_owner_id?: number | null
  pending_owner_acknowledged?: boolean
  ownership_acknowledgement_motivation?: string | null
  id: number
  last_updated: string
  family_id: number
  family_public_id?: string | null
  major_version: number
  predecessor_id?: number | null
  publication_method: "steward_ui" | "programmatic"
  current_published_version?: string | null
  compatibility_status?: "not_assessed" | "compatible" | "broken" | "unknown"
  compatibility_version?: string | null
  compatibility_checked_at?: string | null
  proposed_version?: string | null
  creation_method_known?: boolean
  domain_name: string
  owner_name: string
  data_quality?: DataProductQualitySummary | null
  environment?: string
  asset_count?: number
  predecessor?: ProductMajorSummary | null
  classification_code?: string
  current_release_id?: number | null
  declaration_available?: boolean | null
  can_view_declaration?: boolean
  can_edit?: boolean
  can_delete?: boolean
  can_create_major?: boolean
}
