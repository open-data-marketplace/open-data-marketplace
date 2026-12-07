import { request } from './auth'
import { anonymousVisitor } from './accessState'
import type { AssetPage } from './generated/asset_page'
import type { LineageImportRequest } from './generated/lineage_import_request'
import type { LineageValidation } from './generated/lineage_validation'
import type { LineageLimits } from './generated/lineage_limits'
import type { ManualLineageRequest } from './generated/manual_lineage_request'
export type { LineageValidation, LineageImportRequest, ManualLineageRequest }

// Both builders use the authenticated Marketplace client and server-owned contracts.
export const validateLineage = (data: LineageImportRequest) =>
  request<LineageValidation>('/lineage/import/validate', 'POST', data)
export const importLineage = (data: LineageImportRequest) =>
  request<LineageValidation>('/lineage/import', 'POST', data)
export const validateManualLineage = (data: ManualLineageRequest) =>
  request<LineageValidation>('/lineage/manual/validate', 'POST', data)
export const createManualLineage = (data: ManualLineageRequest) =>
  request<LineageValidation>('/lineage/manual', 'POST', data)
export const lineageLimits = () => request<LineageLimits>('/lineage/import/limits', 'GET')
export const lineageWriteAccess = (id: number) =>
  // Public browsing cannot grant lineage writes and must not probe an authenticated-only endpoint.
  anonymousVisitor.value
    ? Promise.resolve(false)
    : request<boolean>(`/assets/${id}/lineage/write-access`, 'GET')
export const selectableLineageAssets = (search = '') =>
  request<AssetPage>(`/lineage/assets?${new URLSearchParams({ search })}`, 'GET')
export async function downloadLineageTemplate() {
  // Download through the shared client so cookie sessions and API prefixes stay consistent.
  const template = await request<unknown>('/lineage/import/template', 'GET')
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(template, null, 2)], { type: 'application/json' }),
  )
  const link = document.createElement('a')
  link.href = url
  link.download = 'marketplace-lineage.json'
  link.click()
  URL.revokeObjectURL(url)
}
