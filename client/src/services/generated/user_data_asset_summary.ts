import type { UserDomainReference } from './user_domain_reference'

export interface UserDataAssetSummary {
  id: number
  name: string
  display_name: string | null
  asset_type_id: number
  asset_type_name: string
  domain: UserDomainReference | null
  data_product_id: number | null
  data_product_name: string | null
  source_system_id: number | null
  source_system_name: string | null
  status: "active" | "deprecated" | "archived" | "missing"
  updated_at: string
}
