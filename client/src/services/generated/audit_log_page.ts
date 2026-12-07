import type { AuditLogEntry } from './audit_log_entry'

export interface AuditLogPage {
  items: AuditLogEntry[]
  total: number
  offset: number
  limit: number
}
