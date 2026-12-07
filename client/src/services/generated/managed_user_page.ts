import type { ManagedUserResponse } from './managed_user_response'

export interface ManagedUserPage {
  items: ManagedUserResponse[]
  total: number
  catalogue_total: number
  offset: number
  limit: number
}
