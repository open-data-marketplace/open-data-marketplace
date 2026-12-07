import type { TermProperty } from './term_property'

export interface WorkingRevisionWrite {
  kind?: "business_term" | "business_object" | "business_attribute" | null
  name: string
  definition: string
  properties?: TermProperty[]
  change_reason?: string | null
  business_term_owner_id?: number | null
  parent_id?: number | null
}
