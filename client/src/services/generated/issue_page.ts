import type { IssueListItem } from './issue_list_item'

export interface IssuePage {
  items: IssueListItem[]
  total: number
  offset: number
  limit: number
}
