export interface BusinessValueMetadata {
  threshold_used: number
  filters_applied: Record<string, number | number[] | null>
  statuses_evaluated: string[]
  total: number
  limit: number
  offset: number
  returned: number
  has_more: boolean
  evidence_limit_per_item?: number
  generated_at: string
}
