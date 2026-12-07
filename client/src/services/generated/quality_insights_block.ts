import type { DataQualityInsightPage } from './data_quality_insight_page'

export interface QualityInsightsBlock {
  kind?: "quality_insights"
  tool_name: "get_cdes_without_quality_checks" | "get_data_products_without_quality_coverage" | "get_data_products_with_low_quality" | "get_source_systems_without_quality_checks" | "get_use_cases_at_quality_risk"
  data: DataQualityInsightPage
}
