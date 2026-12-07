import type { DataQualityProductAsset } from './data_quality_product_asset'
import type { AssetReference } from './asset_reference'

export interface DataQualityProductAssessment {
  product_id: number
  score: string | null
  rag_status: "green" | "amber" | "red" | "unknown"
  coverage: string
  asset_coverage: string
  total_assets: number
  assets_with_valid_assessments: number
  assets_without_assessments: number
  assets_with_unknown_assessments: number
  total_checks: number
  passed_checks: number
  warned_checks: number
  failed_checks: number
  error_checks: number
  missing_checks: number
  assessed_at: string | null
  assets: DataQualityProductAsset[]
  contributing_assets: DataQualityProductAsset[]
  unknown_assets: AssetReference[]
}
