import type { SemanticEntityType } from './semantic_entity_type'
import type { DomainSummary } from './domain_summary'
import type { IssueSourceProvenance } from './issue_source_provenance'

export interface ChatSource {
  evidence_contract_version?: 1 | null
  entity_type: SemanticEntityType | "data_asset" | "access_request" | "source_system" | "data_domain" | "data_issue"
  entity_id: number
  name: string
  description?: string | null
  domain?: DomainSummary | null
  status: string
  url: string
  evidence?: string[]
  provenance?: IssueSourceProvenance | null
}
