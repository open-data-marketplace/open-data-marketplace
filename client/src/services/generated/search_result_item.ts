export interface SearchResultItem {
  id: number
  title: string
  subtitle?: string | null
  description?: string | null
  domain_id?: number | null
  domain_name?: string | null
  source_system_id?: number | null
  source_system_name?: string | null
  status?: string | null
  owner_id?: number | null
  owner_name?: string | null
  entity_subtype?: string | null
  updated_at?: string | null
  entity_type: "data_asset" | "data_product" | "business_term" | "critical_data_element" | "domain" | "use_case" | "glossary" | "user" | "logical_data_model" | "logical_entity" | "logical_attribute" | "business_rule"
  logical_model_id?: number | null
}
