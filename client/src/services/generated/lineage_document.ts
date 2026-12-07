import type { ImportMetadata } from './import_metadata'
import type { ImportAsset } from './import_asset'
import type { ImportRelation } from './import_relation'

export interface LineageDocument {
  version: "1.0"
  metadata: ImportMetadata
  assets: ImportAsset[]
  relations: ImportRelation[]
}
