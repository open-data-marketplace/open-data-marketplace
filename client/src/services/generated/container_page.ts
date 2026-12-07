import type { ContainerDecision } from './container_decision'
import type { DecisionSummary } from './decision_summary'
import type { DomainAssignmentSummary } from './domain_assignment_summary'

export interface ContainerPage {
  items: ContainerDecision[]
  total: number
  summary: DecisionSummary
  domain_summary: DomainAssignmentSummary[]
}
