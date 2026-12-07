import { ApiError, apiFetch, request } from './auth'
import type { SourceSystemSyncRunRead } from './generated/source_system_sync_run_read'
import type { ScanProgressRead } from './generated/scan_progress_read'
import type { ScanScopeProgress } from './generated/scan_scope_progress'
import type { ScanScopeProgressPage } from './generated/scan_scope_progress_page'

export function queueSourceScan(source: number, headers: Record<string, string>) {
  // Keep idempotent scan submission with the deferred progress workflow, outside catalogue initial loading.
  return request<SourceSystemSyncRunRead>(
    `/source-systems/${source}/sync`,
    'POST',
    undefined,
    headers,
  )
}

export function getSourceScanProgress(
  source: number,
  run: number,
  signal: AbortSignal,
): Promise<ScanProgressRead> {
  // History reuses the same authorized, sanitized journal as the live dialog.
  return request(
    `/source-systems/${source}/sync-runs/${run}/progress`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export function getSourceScanScopes(
  source: number,
  run: number,
  filters: {
    search: string
    status: ScanScopeProgress['status'] | ''
    changesOnly: boolean
    offset: number
  },
  signal: AbortSignal,
): Promise<ScanScopeProgressPage> {
  // Read committed scope snapshots independently of the bounded technical event stream.
  const query = new URLSearchParams({
    search: filters.search,
    changes_only: String(filters.changesOnly),
    offset: String(filters.offset),
    limit: '50',
  })
  if (filters.status) query.set('scope_status', filters.status)
  return request(
    `/source-systems/${source}/sync-runs/${run}/scopes?${query}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export async function streamSourceScanProgress(
  source: number,
  run: number,
  onProgress: (progress: ScanProgressRead) => void,
  signal: AbortSignal,
): Promise<void> {
  // Observation uses the existing authenticated browser transport and never queues work.
  const response = await apiFetch(`/source-systems/${source}/sync-runs/${run}/events`, {
    method: 'GET',
    credentials: 'same-origin',
    headers: { Accept: 'text/event-stream' },
    signal,
  })
  if (!response.ok) throw new ApiError('Scan progress is unavailable.', response.status)
  if (!response.body || !response.headers.get('content-type')?.includes('text/event-stream'))
    throw new Error('Scan progress connection is unavailable.')
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let pending = ''
  let terminal = false
  try {
    // Bounded snapshots replay recent sequence-keyed activity after every reconnect.
    while (true) {
      const { done, value } = await reader.read()
      pending = (pending + decoder.decode(value, { stream: !done })).replace(/\r\n/g, '\n')
      if (pending.length > 1_000_000) throw new Error('Invalid progress stream.')
      let boundary: number
      while ((boundary = pending.indexOf('\n\n')) >= 0) {
        const frame = pending.slice(0, boundary)
        pending = pending.slice(boundary + 2)
        if (frame.includes('event: access_lost')) throw new ApiError('Scan access changed.', 403)
        const data = frame
          .split('\n')
          .filter((line) => line.startsWith('data:'))
          .map((line) => line.slice(5).trimStart())
          .join('\n')
        if (!data) continue
        const progress = JSON.parse(data) as ScanProgressRead
        if (
          progress.run_id !== run ||
          progress.source_system_id !== source ||
          !Number.isInteger(progress.sequence) ||
          !Array.isArray(progress.activities) ||
          progress.activities.length > 100
        )
          throw new Error('Invalid progress stream.')
        onProgress(progress)
        terminal = !['queued', 'running'].includes(progress.status)
      }
      if (done) break
    }
    if (!terminal) throw new Error('Scan progress connection was interrupted.')
  } finally {
    // Navigation cancels only this reader; the durable background scan keeps running.
    await reader.cancel().catch(() => undefined)
    reader.releaseLock()
  }
}

export function cancelSourceScan(source: number, run: number): Promise<ScanProgressRead> {
  // Cancellation revokes durable work on the server; closing a dialog remains observation-only.
  return request<ScanProgressRead>(`/source-systems/${source}/sync-runs/${run}/cancel`, 'POST')
}
