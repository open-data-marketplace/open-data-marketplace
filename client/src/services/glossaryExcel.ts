import { apiFetch } from './auth'
import type { ExcelImportOptions } from './generated/excel_import_options'
import type { ImportView as ApiImportView } from './generated/import_view'
import type { RowPatch } from './generated/row_patch'
import type { CommitResult } from './generated/commit_result'
export type { ImportView, RowPatch, CommitResult }
// Server defaults are included in normal responses; normalize them for safe rendering of older cached responses too.
export type RowResult = ApiImportView['rows'][number] & {
  issues: NonNullable<ApiImportView['rows'][number]['issues']>
  changes: NonNullable<ApiImportView['rows'][number]['changes']>
}
type ImportView = Omit<ApiImportView, 'summary' | 'rows'> & {
  summary: Required<ApiImportView['summary']>
  rows: RowResult[]
}
export type { ExcelImportOptions }

export interface ImportSnapshot {
  session: ImportView
  etag: string
}

export class GlossaryExcelError extends Error {
  // Keep transport status available for permission, expiry and stale-review recovery.
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message)
  }
}

async function checked(path: string, options: RequestInit): Promise<Response> {
  // Use the application's cookie, CSRF and authentication-expiry handling for every Excel request.
  const response = await apiFetch(path, options)
  if (!response.ok) {
    const payload: unknown = await response.json().catch(() => null)
    const detail =
      payload && typeof payload === 'object' && 'detail' in payload ? payload.detail : null
    const message =
      typeof detail === 'string'
        ? detail
        : detail &&
            typeof detail === 'object' &&
            'message' in detail &&
            typeof detail.message === 'string'
          ? detail.message
          : Array.isArray(detail)
            ? detail.map((issue: { msg?: string }) => issue.msg ?? 'Invalid field value').join(' ')
            : 'The glossary Excel request could not be completed. Please try again.'
    throw new GlossaryExcelError(message, response.status)
  }
  return response
}

async function snapshot(response: Response): Promise<ImportSnapshot> {
  // The current session ETag, rather than any individual Term version, protects review corrections and commit.
  const payload = (await response.json()) as ApiImportView
  const session: ImportView = {
    ...payload,
    summary: {
      total: 0,
      new: 0,
      updated: 0,
      unchanged: 0,
      invalid: 0,
      conflict: 0,
      ...payload.summary,
    },
    rows: payload.rows.map((row) => ({
      ...row,
      issues: row.issues ?? [],
      changes: row.changes ?? [],
    })),
  }
  return { session, etag: response.headers.get('ETag') ?? `"${session.row_version}"` }
}

const root = (id: number) => `/glossaries/${id}`
const sessionPath = (id: number, importId: string) =>
  `${root(id)}/excel-imports/${encodeURIComponent(importId)}`

export async function getExcelImportOptions(
  id: number,
  signal?: AbortSignal,
): Promise<ExcelImportOptions> {
  // Show the server's deployment limits before accepting a workbook.
  return (await checked(`${root(id)}/excel-import-options`, { method: 'GET', signal })).json()
}

export async function stageGlossaryExcel(
  id: number,
  file: File,
  signal?: AbortSignal,
): Promise<ImportSnapshot> {
  // Staging never edits catalogue Terms; the browser leaves multipart boundaries to fetch.
  const body = new FormData()
  body.append('file', file)
  return snapshot(await checked(`${root(id)}/excel-imports`, { method: 'POST', body, signal }))
}

export async function getExcelImport(
  id: number,
  importId: string,
  offset = 0,
  signal?: AbortSignal,
): Promise<ImportSnapshot> {
  // Review pages are fetched from the bounded staged set rather than loading every workbook row into Vue.
  return snapshot(
    await checked(`${sessionPath(id, importId)}?offset=${offset}&limit=100`, {
      method: 'GET',
      signal,
    }),
  )
}

export async function patchExcelRow(
  id: number,
  importId: string,
  rowId: number,
  data: RowPatch,
  etag: string,
  signal?: AbortSignal,
): Promise<ImportSnapshot> {
  // Only editable row fields are sent; immutable uploaded evidence and protected IDs remain server-owned.
  return snapshot(
    await checked(`${sessionPath(id, importId)}/rows/${rowId}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json', 'If-Match': etag },
      body: JSON.stringify(data),
      signal,
    }),
  )
}

export async function commitExcelImport(
  id: number,
  importId: string,
  etag: string,
  signal?: AbortSignal,
): Promise<CommitResult> {
  // A retried commit uses the same session identity, allowing the backend to return its original receipt safely.
  return (
    await checked(`${sessionPath(id, importId)}/commit`, {
      method: 'POST',
      headers: { 'If-Match': etag },
      signal,
    })
  ).json()
}

export async function downloadGlossaryExcel(
  id: number,
  kind: 'export' | 'template' | 'errors',
  importId?: string,
): Promise<void> {
  // Always download the whole server-generated workbook, independent of the current catalogue page or filters.
  const path =
    kind === 'errors'
      ? `${sessionPath(id, importId!)}/errors/excel`
      : `${root(id)}/${kind === 'export' ? 'export' : 'import-template'}/excel`
  const response = await checked(path, { method: 'GET' })
  const disposition = response.headers.get('Content-Disposition') ?? ''
  let filename = disposition.match(/filename="?([^";]+)"?/i)?.[1] ?? `glossary-${id}-${kind}.xlsx`
  const encoded = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1]
  if (encoded) {
    try {
      filename = decodeURIComponent(encoded)
    } catch {
      /* Keep the safe basic filename if the server supplied malformed encoding. */
    }
  }
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename.replace(/[/\\\r\n]/g, '-')
  document.body.append(anchor)
  anchor.click()
  anchor.remove()
  // Allow the browser to begin consuming the blob before releasing it; immediate revocation can cancel downloads.
  const release = URL.revokeObjectURL.bind(URL)
  window.setTimeout(() => release(url), 1000)
}
