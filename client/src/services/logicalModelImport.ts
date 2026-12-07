import { request } from './auth'
import type { LogicalImportOptions } from './generated/logical_import_options'
import type { LogicalImportRequest } from './generated/logical_import_request'
import type { LogicalImportPreview } from './generated/logical_import_preview'
import type { LogicalImportResult } from './generated/logical_import_result'

export function getLogicalImportOptions(signal?: AbortSignal): Promise<LogicalImportOptions> {
  // Targets are projected by the server from the person's current governance responsibilities.
  return request('/logical-data-models/import/options', 'GET', undefined, undefined, signal)
}
export function previewLogicalImport(payload: LogicalImportRequest): Promise<LogicalImportPreview> {
  // Review never writes model contents; the returned signature authorizes only this exact plan.
  return request('/logical-data-models/import/preview', 'POST', payload)
}
export function commitLogicalImport(payload: LogicalImportRequest): Promise<LogicalImportResult> {
  // Confirmation reuses the reviewed file and metadata so stale plans fail on the server.
  return request('/logical-data-models/import/commit', 'POST', payload)
}
