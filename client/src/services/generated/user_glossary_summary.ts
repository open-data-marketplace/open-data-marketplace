import type { UserDomainReference } from './user_domain_reference'

export interface UserGlossarySummary {
  id: number
  name: string
  domain: UserDomainReference
  status: "public" | "private"
}
