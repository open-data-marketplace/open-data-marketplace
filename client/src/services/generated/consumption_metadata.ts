export interface ConsumptionMetadata {
  threshold_used: number
  filters_applied: Record<string, number | number[] | null>
  effective_contract_date: string
  deduplication_basis: string
  total: number
  limit: number
  offset: number
  returned: number
  has_more: boolean
  evidence_limit_per_item?: number
  generated_at: string
}
