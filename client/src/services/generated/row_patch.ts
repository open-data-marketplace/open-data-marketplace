import type { TermProperty } from './term_property'

export interface RowPatch {
  name?: string | null
  definition?: string | null
  status?: string | null
  owner_email?: string | null
  properties?: TermProperty[] | null
}
