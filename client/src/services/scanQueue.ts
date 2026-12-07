import { request } from './auth'
import type { ScanQueuePage } from './generated/scan_queue_page'
import type { ScanQueueSource } from './generated/scan_queue_source'
import type { ScanProgressRead } from './generated/scan_progress_read'
import type { SourceSystemSyncRunRead } from './generated/source_system_sync_run_read'

export interface ScanQueueFilters {
  search: string
  sourceId: number | null
  status: SourceSystemSyncRunRead['status'] | ''
  trigger: SourceSystemSyncRunRead['trigger_type'] | ''
  period: 'all' | 'today' | 'week'
  offset: number
}

export function getScanQueue(filters: ScanQueueFilters, signal?: AbortSignal) {
  // The backend applies every filter before exact counting and paging; never filter one page locally.
  const params = new URLSearchParams({
    offset: String(filters.offset),
    limit: '8',
    period: filters.period,
  })
  if (filters.search.trim()) params.set('search', filters.search.trim())
  if (filters.sourceId !== null) params.set('source_id', String(filters.sourceId))
  if (filters.status) params.set('status', filters.status)
  if (filters.trigger) params.set('trigger', filters.trigger)
  return request<ScanQueuePage>(`/source-scan-queue?${params}`, 'GET', undefined, undefined, signal)
}

export function searchQueueSources(search: string, signal?: AbortSignal) {
  // Source options remain bounded and searchable even when many registrations exist.
  return request<ScanQueueSource[]>(
    `/source-scan-queue/sources?${new URLSearchParams({ search })}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export function cancelQueuedScan(id: number) {
  // The server rejects requests that started between the displayed snapshot and confirmation.
  return request<ScanProgressRead>(`/source-scan-queue/${id}/cancel`, 'POST')
}
