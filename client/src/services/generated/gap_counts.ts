import type { Metric } from './metric'

export interface GapCounts {
  eligible_total: number
  missing_description: Metric | null
  missing_owner: Metric | null
  both_total: number | null
  both_percentage: number | null
  percentage_status: "available" | "not_applicable"
}
