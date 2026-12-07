import type { Attribution } from './attribution'

export interface CoverageRecord {
  id: number
  display_name: string
  classification: "fully_covered" | "partially_covered" | "uncovered" | "unmapped"
  linked_assets: number
  covered_assets: number
  uncovered_assets: number
  attribution: Attribution
}
