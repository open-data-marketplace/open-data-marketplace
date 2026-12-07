import { request } from './auth'
import type { AuditLogEntry } from './generated/audit_log_entry'
import type { AuditLogPage } from './generated/audit_log_page'

export type AuditLogOptions = Pick<AuditLogPage, 'offset' | 'limit'> & {
  operation?: AuditLogEntry['operation']
  actor_kind?: AuditLogEntry['actor_kind']
  actor_search?: string
}

export function getAuditLog(options: AuditLogOptions, signal?: AbortSignal) {
  // Filtering and pagination stay on the server so retained history is never downloaded in full.
  const params = new URLSearchParams({
    offset: String(options.offset),
    limit: String(options.limit),
  })
  if (options.operation) params.set('operation', options.operation)
  if (options.actor_kind) params.set('actor_kind', options.actor_kind)
  if (options.actor_search) params.set('actor_search', options.actor_search)
  return request<AuditLogPage>(`/admin/audit-log?${params}`, 'GET', undefined, undefined, signal)
}
