import { request } from './auth'
import type { ManualAssetEditorRow } from './generated/manual_asset_editor_row'
import type { ManualAssetEditorSave } from './generated/manual_asset_editor_save'

function editorPath(sourceCode: string, parentId?: number): string {
  // A parent scopes the same editor to the Columns of one Table or View.
  const path = `/manual-sources/${encodeURIComponent(sourceCode)}/assets/editor`
  return parentId ? `${path}?parent_asset_id=${parentId}` : path
}

export function loadManualAssetEditor(sourceCode: string, parentId?: number, signal?: AbortSignal) {
  // Read current editable values and the version of every row in the chosen scope.
  return request<ManualAssetEditorRow[]>(
    editorPath(sourceCode, parentId),
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export function saveManualAssetEditor(
  sourceCode: string,
  parentId: number | undefined,
  data: ManualAssetEditorSave,
) {
  // A single request commits all changed rows and rejects stale drafts atomically.
  return request<void>(editorPath(sourceCode, parentId), 'PATCH', data)
}
