import type { CatalogConflict } from './catalog_conflict'
import type { DecisionSummary } from './decision_summary'
import type { DomainAssignmentSummary } from './domain_assignment_summary'
import type { PolicyRead } from './policy_read'

export interface PreviewRead {
  validation?: CatalogConflict[]
  token: string
  containers: number
  eligible: number
  conflicts: number
  existing_assets: number | null
  excluded_assets: number | null
  domain_changes: number | null
  ownership_exceptions?: number | null
  leaving_assets?: number | null
  summary?: DecisionSummary
  domain_summary?: DomainAssignmentSummary[]
  new_assets?: number | null
  policy?: PolicyRead | null
}
