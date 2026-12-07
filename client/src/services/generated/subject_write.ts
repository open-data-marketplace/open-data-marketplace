export interface SubjectWrite {
  subject_type: "asset" | "data_product" | "business_term" | "glossary" | "data_domain" | "application_domain" | "source_system" | "use_case" | "data_use_contract"
  subject_id: number
  role?: "PRIMARY" | "AFFECTED" | "ROOT_CAUSE"
}
