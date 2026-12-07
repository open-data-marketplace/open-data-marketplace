import type { UserDomainReference } from './user_domain_reference'

export interface UserDomainResponsibilitySummary {
  id: number
  role: "steward" | "lead_data_steward" | "data_domain_owner"
  role_label: string
  description: string
  domain: UserDomainReference
}
