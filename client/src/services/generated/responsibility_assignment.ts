import type { PersonReference } from './person_reference'

export interface ResponsibilityAssignment {
  role: "data_owner" | "data_product_owner" | "data_domain_owner" | "lead_data_steward" | "data_steward" | "application_owner" | "data_custodian" | "use_case_owner" | "cde_steward"
  person: PersonReference
  assignment_scope: string
  origin: "direct" | "inherited" | "related"
  source_entity_type: string
  source_entity_id: number
  accountability: "established" | "supporting"
}
