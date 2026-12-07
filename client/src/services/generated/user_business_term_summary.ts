import type { UserDomainReference } from './user_domain_reference'

export interface UserBusinessTermSummary {
  id: number
  name: string
  status: "draft" | "published"
  archived: boolean
  glossary_id: number
  glossary_name: string
  domain: UserDomainReference
  updated_at: string
}
