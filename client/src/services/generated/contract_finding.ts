import type { GapRecord } from './gap_record'
import type { AnalysisEvidence } from './analysis_evidence'

export interface ContractFinding {
  record: GapRecord
  categories: ("no_contract_associations" | "future_contract" | "expired_contract" | "pending_product_approval" | "rejected_evidence" | "proposed_contract" | "inactive_consuming_use_case")[]
  evidence: AnalysisEvidence[]
  evidence_total: number
  evidence_truncated: boolean
}
