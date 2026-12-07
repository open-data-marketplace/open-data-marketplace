import type { ComparedRelease } from './compared_release'
import type { ReleaseChange } from './release_change'
import type { DeclarationIssue } from './declaration_issue'

export interface AffectedMajor {
  data_product_id: number
  major_version: number
  environment: string
  compared_release: ComparedRelease
  shared_asset_ids: number[]
  changes: ReleaseChange[]
  blockers: DeclarationIssue[]
  warnings: DeclarationIssue[]
}
