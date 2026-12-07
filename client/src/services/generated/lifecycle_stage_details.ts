import type { IssueHistoryDetails } from './issue_history_details'

export interface LifecycleStageDetails {
  stage: "NEW" | "TRIAGE" | "PLANNED" | "IN_PROGRESS" | "VERIFICATION" | "CLOSED"
  history: IssueHistoryDetails | null
}
