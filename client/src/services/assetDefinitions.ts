import { ApiError, apiFetch } from './auth'
import type { AssetDefinitionPreview } from './generated/asset_definition_preview'
import type { AssetDefinitionResult } from './generated/asset_definition_result'

export type { AssetDefinitionPreview }

export async function checkedWorkbook(path: string, options: RequestInit): Promise<Response> {
  // Keep the normal session and CSRF protections on workbook downloads and writes.
  const response = await apiFetch(path, options)
  if (!response.ok) {
    const payload: unknown = await response.json().catch(() => null)
    const detail =
      payload && typeof payload === 'object' && 'detail' in payload ? payload.detail : null
    throw new ApiError(
      typeof detail === 'string'
        ? detail
        : 'The workbook request could not be completed. Please try again.',
      response.status,
    )
  }
  return response
}

export async function exportAssetDefinitions(assetId: number): Promise<void> {
  // One action downloads the whole selected hierarchy without another dialog.
  const response = await checkedWorkbook(`/assets/${assetId}/definitions/excel`, { method: 'GET' })
  await downloadWorkbook(response, `asset-${assetId}-definitions.xlsx`)
}

export async function downloadWorkbook(response: Response, filename: string): Promise<void> {
  // Use an object URL so the authenticated response downloads without leaving the page.
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  document.body.append(anchor)
  anchor.click()
  anchor.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export async function previewAssetDefinitions(
  assetId: number,
  file: File,
): Promise<AssetDefinitionPreview> {
  // Preview uploads only the attachment; no catalogue records are changed.
  const body = new FormData()
  body.set('file', file)
  return (
    await checkedWorkbook(`/assets/${assetId}/definitions/preview`, { method: 'POST', body })
  ).json()
}

export async function importAssetDefinitions(
  assetId: number,
  file: File,
  token: string,
): Promise<AssetDefinitionResult> {
  // Resubmit the exact reviewed attachment with the server-issued concurrency proof.
  const body = new FormData()
  body.set('file', file)
  body.set('token', token)
  return (
    await checkedWorkbook(`/assets/${assetId}/definitions/import`, { method: 'POST', body })
  ).json()
}
