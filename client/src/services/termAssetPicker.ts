import { request } from './auth'
import type { TermAssetPickerPage } from './generated/term_asset_picker_page'
import type { TermAssetMappingRead } from './generated/term_asset_mapping_read'
import type { TermAssetSelection } from './generated/term_asset_selection'

const pickerPath = (termId: number) => `/business-terms/${termId}/asset-mapping-picker`

// Scope and exclusions are evaluated by the server before pagination.
export function listTermAssetPicker(
  termId: number,
  options: { linked: boolean; search?: string; typeId?: string; offset: number },
  signal?: AbortSignal,
) {
  const params = new URLSearchParams({
    linked: String(options.linked),
    offset: String(options.offset),
  })
  if (options.search?.trim()) params.set('search', options.search.trim())
  if (options.typeId) params.set('asset_type_id', options.typeId)
  return request<TermAssetPickerPage>(
    `${pickerPath(termId)}?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

// Keep all selected mappings together if any Asset becomes ineligible before saving.
export const linkTermAssets = (termId: number, selection: TermAssetSelection) =>
  request<TermAssetMappingRead[]>(pickerPath(termId), 'POST', selection)

export const unlinkTermAsset = (termId: number, assetId: number) =>
  request<void>(`/business-terms/${termId}/asset-mappings/${assetId}`, 'DELETE')
