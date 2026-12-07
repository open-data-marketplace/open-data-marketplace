import type { ManualWorkbookChange } from './manual_workbook_change'

export interface ManualWorkbookRow {
  row: number
  global_asset_name: string
  asset_type: string
  action: "create" | "update" | "unchanged"
  changes: ManualWorkbookChange[]
}
