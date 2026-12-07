import { request } from './auth'
import type { CatalogWorklist } from './generated/catalog_worklist'
import type { CatalogOperation } from './generated/catalog_operation'
import type { CatalogMutation } from './generated/catalog_mutation'
export type { CatalogOperation, CatalogWorklist }
const path = (source: number, policy: number) =>
  `/source-systems/${source}/scan-policies/${policy}/catalog-review`
export const saveCatalogOperation = (source: number, policy: number, data: CatalogOperation) =>
  request<CatalogMutation>(path(source, policy), 'POST', data)

export const catalogSnapshot = (source: number, policy: number, signal?: AbortSignal) =>
  request<CatalogWorklist>(`${path(source, policy)}/snapshot`, 'GET', undefined, undefined, signal)

export const validateCatalogSnapshot = (source: number, policy: number, data: CatalogOperation) =>
  request<CatalogWorklist>(`${path(source, policy)}/snapshot`, 'POST', data)

// A private editor buffer is not a rule and never participates in scan eligibility.
export const getCatalogEditor = (source: number, policy: number) =>
  request<import('./generated/catalog_editor_read').CatalogEditorRead>(
    `/source-systems/${source}/scan-policies/${policy}/catalog-editor`,
    'GET',
  )
export const saveCatalogEditor = (
  source: number,
  policy: number,
  data: import('./generated/catalog_editor_update').CatalogEditorUpdate,
) =>
  request<import('./generated/catalog_editor_read').CatalogEditorRead>(
    `/source-systems/${source}/scan-policies/${policy}/catalog-editor`,
    'PUT',
    data,
  )
