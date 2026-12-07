import type { EventRead } from './event_read'
import type { IssueRevisionRead } from './issue_revision_read'
import type { HistoryField } from './history_field'
import type { HistoryChange } from './history_change'

export interface IssueHistoryDetails {
  event: EventRead | null
  current_version: IssueRevisionRead | null
  previous_version: IssueRevisionRead | null
  source: string
  captured_fields: HistoryField[]
  changes: HistoryChange[]
  additional_information: string[]
}
