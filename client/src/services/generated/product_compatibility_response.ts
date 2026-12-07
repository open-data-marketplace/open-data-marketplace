import type { SourceCompatibilityAssessment } from './source_compatibility_assessment'

export interface ProductCompatibilityResponse {
  data_product_id: number
  version: string | null
  status: "not_assessed" | "compatible" | "broken" | "unknown"
  checked_at: string | null
  sources: SourceCompatibilityAssessment[]
}
