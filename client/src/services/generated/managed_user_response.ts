import type { UserDomainResponsibilitySummary } from './user_domain_responsibility_summary'
import type { ManagedTechnicalResponsibility } from './managed_technical_responsibility'

export interface ManagedUserResponse {
  id: number
  username: string
  firstname: string
  lastname: string
  email: string
  role: "guest" | "admin" | "central_data_steward"
  is_disabled: boolean
  last_login_at?: string | null
  roles_and_responsibilities: UserDomainResponsibilitySummary[]
  technical_responsibilities?: ManagedTechnicalResponsibility[]
  owned_data_product_count?: number
  open_issue_count: number
}
