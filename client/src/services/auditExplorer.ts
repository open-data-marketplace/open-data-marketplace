import { apiFetch, ApiError, request } from './auth'
import type { AuditSearch } from './generated/audit_search'
import type { AuditExplorerPage } from './generated/audit_explorer_page'
import type { AuditSubjectOption } from './generated/audit_subject_option'

const root = '/admin/audit-log'
export function auditParameters(filters: AuditSearch): URLSearchParams {
  // Every view and export sends the same submitted filter values to the server.
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(filters)) {
    if (value !== undefined && value !== null && value !== '') params.set(key, String(value))
  }
  return params
}
export function searchAudit(filters: AuditSearch, cursor?: string, signal?: AbortSignal) {
  // Cursor navigation retains the server snapshot rather than using deep offsets.
  const params = auditParameters(filters)
  params.set('limit', '25')
  if (cursor) params.set('cursor', cursor)
  return request<AuditExplorerPage>(
    `${root}/records?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}
export function getAuditSubjects(signal?: AbortSignal) {
  // Canonical subjects are discovered from the protected backend vocabulary.
  return request<AuditSubjectOption[]>(`${root}/subjects`, 'GET', undefined, undefined, signal)
}
export async function exportAudit(filters: AuditSearch, snapshot: string, format: 'csv' | 'json') {
  // Reuse the established authenticated blob download pattern; no credential enters the URL.
  const params = auditParameters(filters)
  params.set('snapshot', snapshot)
  params.set('format', format)
  const response = await apiFetch(`${root}/export?${params}`, { method: 'GET' })
  if (!response.ok) {
    const error = await response.json().catch(() => null)
    throw new ApiError(
      typeof error?.detail === 'string' ? error.detail : 'Audit export failed. Please retry.',
      response.status,
    )
  }
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `marketplace-audit.${format}`
  document.body.append(anchor)
  anchor.click()
  anchor.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export async function getAuditDomainOptions(signal?: AbortSignal) {
  // Reuse bounded catalogue endpoints; exact historical IDs remain available beyond these suggestions.
  const [domains, applications] = await Promise.all([
    request<import('./generated/domain').Domain[]>(
      '/domains?offset=0&limit=100',
      'GET',
      undefined,
      undefined,
      signal,
    ),
    request<import('./generated/application_domain').ApplicationDomain[]>(
      '/application-domains?offset=0&limit=100',
      'GET',
      undefined,
      undefined,
      signal,
    ),
  ])
  return { domains, applications }
}
