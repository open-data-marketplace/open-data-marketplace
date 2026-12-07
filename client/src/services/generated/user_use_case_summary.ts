import type { UserDomainReference } from './user_domain_reference'

export interface UserUseCaseSummary {
  id: number
  name: string
  ownership_role: "owner"
  domain: UserDomainReference
  status: "proposed" | "active" | "retired"
  updated_at: string
}
