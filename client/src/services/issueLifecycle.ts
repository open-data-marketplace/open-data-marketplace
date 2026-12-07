import type { LifecycleStageDetails } from './generated/lifecycle_stage_details'

export type IssueStage = LifecycleStageDetails['stage']

// Ordering is shared by navigation, historical titles and all previous-stage guards.
export const ISSUE_LIFECYCLE = [
  { status: 'NEW', label: 'New', title: 'Issue reported' },
  { status: 'TRIAGE', label: 'Triage', title: 'Triage details' },
  { status: 'PLANNED', label: 'Planned', title: 'Planning details' },
  { status: 'IN_PROGRESS', label: 'In progress', title: 'In progress details' },
  { status: 'VERIFICATION', label: 'Verification', title: 'Verification details' },
  { status: 'CLOSED', label: 'Closed', title: 'Closed details' },
] as const satisfies readonly { status: IssueStage; label: string; title: string }[]

export function isPreviousStage(stage: IssueStage, current: string): boolean {
  // Unknown states cannot make a current or future stage actionable.
  return (
    ISSUE_LIFECYCLE.findIndex((entry) => entry.status === stage) <
    ISSUE_LIFECYCLE.findIndex((entry) => entry.status === current)
  )
}
