import type { EntitySummary } from './entity_summary'
import type { Attribution } from './attribution'
import type { ResponsibilityAssignment } from './responsibility_assignment'

export interface ResponsibilityContext {
  entity: EntitySummary
  attribution: Attribution
  ownership_status: "assigned" | "missing" | "conflicting" | "not_applicable"
  assignments: ResponsibilityAssignment[]
  missing_roles: string[]
  assignment_total: number
  assignments_truncated: boolean
}
