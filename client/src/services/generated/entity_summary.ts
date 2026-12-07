export interface EntitySummary {
  entity_type: "use_case" | "data_product" | "data_asset" | "critical_data_element"
  entity_id: number
  name: string
  status: string
  canonical_url: string
}
