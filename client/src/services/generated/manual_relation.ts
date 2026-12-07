import type { ImportTransformation } from './import_transformation'

export interface ManualRelation {
  source_asset_id: number
  target_asset_id: number
  transformation?: ImportTransformation | null
}
