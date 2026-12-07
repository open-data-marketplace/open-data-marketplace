import type { AnalysisEvidence } from './analysis_evidence'
import type { EvidencePagination } from './evidence_pagination'

export interface ContextSection {
  name: "business_values" | "data_use_contracts" | "consuming_use_cases" | "discovery_use_cases" | "business_terms" | "assets" | "source_system" | "attribution" | "ownership" | "containment" | "designation" | "approval"
  items: AnalysisEvidence[]
  pagination: EvidencePagination
}
