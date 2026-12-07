import type { CoverageRecord } from './coverage_record'
import type { EvaluationMetadata } from './evaluation_metadata'

export interface CoveragePage {
  key: "approved_cdes_with_data_quality_coverage_gaps" | "data_products_with_data_quality_coverage_gaps" | "source_systems_with_data_quality_coverage_gaps" | "data_assets_without_active_checks"
  classification: "fully_covered" | "partially_covered" | "uncovered" | "unmapped" | null
  total: number
  page: number
  page_size: number
  records: CoverageRecord[]
  evaluation: EvaluationMetadata
}
