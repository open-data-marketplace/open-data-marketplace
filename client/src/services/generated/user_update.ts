import type { UserDomainResponsibilityInput } from './user_domain_responsibility_input'

export interface UserUpdate {
  username: string
  email: string
  firstname?: string | null
  lastname?: string | null
  password?: string | null
  current_password?: string | null
  role?: "guest" | "admin" | "central_data_steward" | null
  roles_and_responsibilities?: UserDomainResponsibilityInput[] | null
  is_disabled?: boolean | null
}
