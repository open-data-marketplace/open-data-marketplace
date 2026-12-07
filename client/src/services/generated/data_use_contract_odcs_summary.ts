import type { DataUseContractScopeSummary } from './data_use_contract_scope_summary'

export interface DataUseContractOdcsSummary {
  current?: DataUseContractScopeSummary | null
  effective?: DataUseContractScopeSummary | null
  implemented?: DataUseContractScopeSummary | null
  workflow_state?: "requested" | "under_amendment" | "awaiting_approval" | "approved" | "implemented" | "rejected" | null
  addendum_count?: number
}
