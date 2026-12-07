import type { AuditSearch } from './audit_search'
import type { AuditExplorerEntry } from './audit_explorer_entry'
import type { AuditStatistics } from './audit_statistics'

export interface AuditExplorerPage {
  filters: AuditSearch
  items: AuditExplorerEntry[]
  statistics: AuditStatistics
  next_cursor: string | null
  snapshot: string
  date_from: string
  date_to: string
}
