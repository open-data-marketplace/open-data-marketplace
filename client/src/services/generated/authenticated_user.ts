import type { UserDomainResponsibilitySummary } from './user_domain_responsibility_summary'

export interface AuthenticatedUser {
  id: number
  username: string
  firstname: string
  lastname: string
  email: string
  role: "guest" | "admin" | "central_data_steward"
  is_disabled: boolean
  last_login_at?: string | null
  roles_and_responsibilities: UserDomainResponsibilitySummary[]
  start_domain_id?: number | null
}
