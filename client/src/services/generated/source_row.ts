import type { Metric } from './metric'
import type { Attribution } from './attribution'

export interface SourceRow {
  eligible_total: number
  missing_description: Metric | null
  missing_owner: Metric | null
  both_total: number | null
  both_percentage: number | null
  percentage_status: "available" | "not_applicable"
  source_system_id: number | null
  name: string
  canonical_url: string | null
  attribution: Attribution
  source_unassigned: boolean
}
