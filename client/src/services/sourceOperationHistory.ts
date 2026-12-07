import { apiFetch, ApiError, request } from './auth'
import type { ScanHistoryFilters } from './generated/scan_history_filters'
import type { ScanHistoryRead } from './generated/scan_history_read'
import type { ScanHistoryPage } from './generated/scan_history_page'
import type { ScopeReportFilters } from './generated/scope_report_filters'
import type { ScanScopeReportPage } from './generated/scan_scope_report_page'

export type { ScanHistoryFilters, ScanHistoryRead }

export function historyParameters(
  filters: ScanHistoryFilters | ScopeReportFilters,
): URLSearchParams {
  // Search, filtering and pagination belong to the server, including exported history.
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(filters)) {
    if (value !== undefined && value !== null && value !== '') params.set(key, String(value))
  }
  return params
}

export const getScopeReport = (
  sourceId: number,
  operationId: number,
  filters: ScopeReportFilters = {},
  signal?: AbortSignal,
) =>
  request<ScanScopeReportPage>(
    `/source-systems/${sourceId}/scan-history/${operationId}/scopes?${historyParameters(filters)}`,
    'GET',
    undefined,
    undefined,
    signal,
  )

export async function exportScopeReport(
  sourceId: number,
  operationId: number,
  filters: ScopeReportFilters,
  signal?: AbortSignal,
): Promise<void> {
  const params = historyParameters(filters)
  for (const key of ['offset', 'limit', 'parent_scope_id']) params.delete(key)
  const response = await apiFetch(
    `/source-systems/${sourceId}/scan-history/${operationId}/scopes/export?${params}`,
    { method: 'GET', signal },
  )
  if (!response.ok) throw new ApiError('Scope export failed. Please retry.', response.status)
  const blob = await response.blob()
  if (signal?.aborted) return
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `source-${sourceId}-operation-${operationId}-scopes.csv`
  document.body.append(anchor)
  anchor.click()
  anchor.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
export const listOperationHistory = (
  sourceId: number,
  filters: ScanHistoryFilters = {},
  signal?: AbortSignal,
) =>
  // The protected endpoint is used only by Source operators; public browsing keeps its existing projection.
  request<ScanHistoryPage>(
    `/source-systems/${sourceId}/scan-history?${historyParameters(filters)}`,
    'GET',
    undefined,
    undefined,
    signal,
  )

export const getOperationHistory = (sourceId: number, operationId: number, signal?: AbortSignal) =>
  // Operation IDs are distinct from worker run IDs and always remain bound to their Source.
  request<ScanHistoryRead>(
    `/source-systems/${sourceId}/scan-history/${operationId}`,
    'GET',
    undefined,
    undefined,
    signal,
  )

export async function exportOperationHistory(
  sourceId: number,
  filters: ScanHistoryFilters,
  signal?: AbortSignal,
): Promise<void> {
  // Export every matching page, preserving one CSV header and excluding new requests after export began.
  const parts: string[] = []
  const bounded = { ...filters, until: filters.until || new Date().toISOString() }
  let total = 1
  for (let offset = 0; offset < total; offset += 1000) {
    const params = historyParameters({ ...bounded, offset, limit: 1000 })
    const response = await apiFetch(`/source-systems/${sourceId}/scan-history/export?${params}`, {
      method: 'GET',
      signal,
    })
    if (!response.ok) throw new ApiError('History export failed. Please retry.', response.status)
    const countHeader = response.headers.get('X-Total-Count')
    const size = countHeader === null ? NaN : Number(countHeader)
    if (!Number.isSafeInteger(size) || size < 0)
      throw new Error('History export size is unavailable')
    if (offset === 0) total = size
    const csv = await response.text()
    parts.push(offset === 0 ? csv : csv.replace(/^[^\r\n]*\r?\n/, ''))
  }
  if (signal?.aborted) return
  const url = URL.createObjectURL(new Blob(parts, { type: 'text/csv;charset=utf-8' }))
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `source-${sourceId}-scan-history.csv`
  document.body.append(anchor)
  anchor.click()
  anchor.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
