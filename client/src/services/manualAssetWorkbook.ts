import { checkedWorkbook, downloadWorkbook } from './assetDefinitions'
import type { ManualWorkbookPreview } from './generated/manual_workbook_preview'
import type { ManualWorkbookResult } from './generated/manual_workbook_result'

function workbookPath(sourceCode: string) {
  // Every upload belongs to the Source system selected in the page.
  return `/manual-sources/${encodeURIComponent(sourceCode)}/assets/workbook`
}

export async function downloadManualAssetTemplate(sourceCode: string): Promise<void> {
  // The download retains the normal Marketplace session.
  const response = await checkedWorkbook(`${workbookPath(sourceCode)}/template`, { method: 'GET' })
  await downloadWorkbook(response, `${sourceCode}-assets.xlsx`)
}

export async function previewManualWorkbook(
  sourceCode: string,
  file: File,
): Promise<ManualWorkbookPreview> {
  // Preview validates only and returns a proof when the whole workbook can be reviewed.
  const body = new FormData()
  body.set('file', file)
  return (
    await checkedWorkbook(`${workbookPath(sourceCode)}/preview`, { method: 'POST', body })
  ).json()
}

export async function importManualWorkbook(
  sourceCode: string,
  file: File,
  token: string,
): Promise<ManualWorkbookResult> {
  // Confirm the original attachment and its exact server-issued review.
  const body = new FormData()
  body.set('file', file)
  body.set('token', token)
  return (
    await checkedWorkbook(`${workbookPath(sourceCode)}/import`, { method: 'POST', body })
  ).json()
}
