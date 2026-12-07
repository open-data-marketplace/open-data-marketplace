import type { AssetDefinitionRow } from './asset_definition_row'
import type { AssetDefinitionIssue } from './asset_definition_issue'

export interface AssetDefinitionPreview {
  rows: AssetDefinitionRow[]
  issues: AssetDefinitionIssue[]
  changed: number
  unchanged: number
  blank: number
  token: string | null
}
