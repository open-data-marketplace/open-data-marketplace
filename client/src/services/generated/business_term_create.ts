import type { TermProperty } from './term_property'

export interface BusinessTermCreate {
  kind?: "business_term" | "business_object" | "business_attribute"
  glossary_id: number
  parent_id?: number | null
  archived?: false
  name: string
  definition: string
  status?: "draft" | "published"
  business_term_owner_id: number
  properties?: TermProperty[]
}
