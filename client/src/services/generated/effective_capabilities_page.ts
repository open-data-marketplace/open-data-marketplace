import type { EffectiveCapabilityItem } from './effective_capability_item'

export interface EffectiveCapabilitiesPage {
  resource_type: "logical_data_model" | "business_rule" | "data_issue" | "critical_data_element" | "business_object" | "business_attribute" | "collection" | "domain" | "glossary" | "business_term" | "data_product" | "use_case" | "data_use_contract" | "technical_metadata" | "source_system" | "data_asset" | "data_management_maturity" | "platform_administration"
  items: EffectiveCapabilityItem[]
}
