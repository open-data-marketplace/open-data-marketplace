import type { CoverageAsset } from './coverage_asset'
import type { EvaluationMetadata } from './evaluation_metadata'

export interface CoverageAssetPage {
  key: "approved_cdes_with_data_quality_coverage_gaps" | "data_products_with_data_quality_coverage_gaps" | "source_systems_with_data_quality_coverage_gaps" | "data_assets_without_active_checks"
  parent_id: number
  total: number
  page: number
  page_size: number
  records: CoverageAsset[]
  evaluation: EvaluationMetadata
}
