import type { IssueRevisionRead } from './issue_revision_read'
import type { IssueFieldChange } from './issue_field_change'

export interface IssueRevisionComparison {
  older: IssueRevisionRead
  newer: IssueRevisionRead
  changes: IssueFieldChange[]
}
