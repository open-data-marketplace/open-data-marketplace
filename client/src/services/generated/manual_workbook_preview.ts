import type { ManualWorkbookRow } from './manual_workbook_row'
import type { AssetDefinitionIssue } from './asset_definition_issue'

export interface ManualWorkbookPreview {
  created?: number
  updated?: number
  unchanged?: number
  rows: ManualWorkbookRow[]
  issues: AssetDefinitionIssue[]
  token?: string | null
}
