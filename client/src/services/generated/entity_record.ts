import type { Attribution } from './attribution'

export interface EntityRecord {
  id: number
  display_name: string
  status: string
  attribution: Attribution
  matches_numerator: boolean
  reason_code?: string | null
  reason?: string | null
  context?: string | null
}
