import type { StrategicImportance } from './strategic_importance'
import type { StrategicDriverCode } from './strategic_driver_code'
import type { UserIdentity } from './user_identity'
import type { ExposureProduct } from './exposure_product'
import type { BusinessValueSummary } from './business_value_summary'
import type { QualityExposure } from './quality_exposure'

export interface UseCaseOverviewItem {
  strategic_importance?: StrategicImportance | null
  strategic_drivers?: StrategicDriverCode[]
  strategic_justification?: string | null
  strategic_assessed_at?: string | null
  strategic_assessed_by_user_id?: number | null
  strategic_assessed_by?: UserIdentity | null
  id: number
  name: string
  description: string
  business_objective: string
  type: "offensive" | "defensive"
  use_case_owner_id: number
  domain_id: number
  status: "proposed" | "active" | "retired"
  created_at: string
  updated_at: string
  data_quality_products?: ExposureProduct[]
  domain_name: string
  owner_name: string
  business_value_summary: BusinessValueSummary
  linked_data_product_count: number
  data_quality_exposure: QualityExposure
}
