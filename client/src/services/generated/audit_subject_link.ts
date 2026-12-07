export interface AuditSubjectLink {
  subject_type: "user" | "data_domain" | "application_domain" | "data_product" | "use_case" | "data_use_contract" | "business_term" | "glossary" | "data_asset" | "critical_data_element" | "data_issue" | "data_quality" | "classification" | "tag"
  subject_id: string
  relationship: "primary" | "related" | "affected"
  display_name?: string | null
}
