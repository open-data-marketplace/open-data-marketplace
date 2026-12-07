export interface UserDomainResponsibilityInput {
  domain_id: number
  role: "steward" | "lead_data_steward" | "data_domain_owner"
}
