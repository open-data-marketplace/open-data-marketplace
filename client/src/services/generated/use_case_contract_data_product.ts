import type { DomainResponse } from './domain_response'
import type { UserIdentity } from './user_identity'

export interface UseCaseContractDataProduct {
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
  domain: DomainResponse
  owner: UserIdentity
  contract_count: number
}
