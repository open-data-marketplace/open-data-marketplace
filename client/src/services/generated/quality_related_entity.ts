export interface QualityRelatedEntity {
  entity_type: "critical_data_element" | "business_term" | "data_product" | "source_system" | "use_case" | "data_asset" | "data_quality_check"
  entity_id: number
  name: string
  url?: string | null
}
