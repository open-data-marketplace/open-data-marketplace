import type { ScopeCountDomain } from './scope_count_domain'

export interface ScopeCountsRead {
  preview_token: string
  observed_at: string
  status: "complete" | "partial"
  domains: ScopeCountDomain[]
  diagnostics?: string[]
}
