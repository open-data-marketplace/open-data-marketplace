import type { ImpactChange } from './impact_change'

export interface ImpactResponse {
  total: number
  counts_by_type: Record<string, number>
  sample: ImpactChange[]
  sample_truncated: boolean
  operation?: "replace_direct"
}
