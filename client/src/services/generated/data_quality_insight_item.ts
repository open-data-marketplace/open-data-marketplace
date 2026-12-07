import type { QualityRelatedEntity } from './quality_related_entity'

export interface DataQualityInsightItem {
  entity_type: "critical_data_element" | "business_term" | "data_product" | "source_system" | "use_case" | "data_asset"
  entity_id: number
  name: string
  url: string
  finding_type: "unresolved_asset_mapping" | "no_active_checks" | "partial_active_check_coverage" | "low_quality" | "potential_quality_risk" | "unassessed_quality_coverage"
  severity: "low" | "medium" | "high" | "critical"
  data_domain_id?: number | null
  data_domain_name?: string | null
  owner_id?: number | null
  owner_name?: string | null
  criticality?: string | null
  total_assets?: number
  assets_with_checks?: number
  assets_without_checks?: number
  active_check_count?: number
  coverage?: string | null
  quality_score?: string | null
  rag_status?: "green" | "amber" | "red" | "unknown" | null
  assessment_coverage?: string | null
  assessed_at?: string | null
  reason: string
  recommendation: string
  associated_business_terms?: QualityRelatedEntity[]
  associated_products?: QualityRelatedEntity[]
  unassessed_products?: QualityRelatedEntity[]
  associated_assets?: QualityRelatedEntity[]
  lowest_scoring_assets?: QualityRelatedEntity[]
  relevant_assets?: QualityRelatedEntity[]
  relevant_checks?: QualityRelatedEntity[]
  critical_failures?: QualityRelatedEntity[]
  related_entities_truncated?: boolean
}
