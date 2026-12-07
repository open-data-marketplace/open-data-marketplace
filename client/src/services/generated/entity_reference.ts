export interface EntityReference {
  entity_type: "use_case" | "data_product" | "data_asset" | "critical_data_element"
  entity_id: number
}
