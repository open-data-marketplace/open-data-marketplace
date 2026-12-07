import type { ContributionDenial } from './contribution_denial'

export interface EffectiveCapabilities {
  resource_type: "logical_data_model" | "business_rule" | "data_issue" | "critical_data_element" | "business_object" | "business_attribute" | "collection" | "domain" | "glossary" | "business_term" | "data_product" | "use_case" | "data_use_contract" | "technical_metadata" | "source_system" | "data_asset" | "data_management_maturity" | "platform_administration"
  contribution_restriction?: ContributionDenial | null
  read?: boolean
  read_contribution_history?: boolean
  create?: boolean
  edit?: boolean
  edit_description?: boolean
  scan?: boolean
  access_filter_groups?: boolean
  delete?: boolean
  publish?: boolean
  archive?: boolean
  restore?: boolean
  manage_relationships?: boolean
  manage_ownership?: boolean
  manage_stewards?: boolean
  manage_assets?: boolean
  manage_logical_mappings?: boolean
  manage_classification?: boolean
  certify?: boolean
  link_business_terms?: boolean
  submit_access_request?: boolean
  edit_pending_request?: boolean
  approve_access_request?: boolean
  reject_access_request?: boolean
}
