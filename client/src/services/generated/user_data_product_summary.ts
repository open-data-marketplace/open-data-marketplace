import type { UserDomainReference } from './user_domain_reference'

export interface UserDataProductSummary {
  id: number
  name: string
  domain: UserDomainReference
  type: "source-system aligned" | "subject-oriented" | "use case-specific"
  status: "ideation" | "design" | "build" | "published" | "contained" | "retired"
  last_updated: string
}
