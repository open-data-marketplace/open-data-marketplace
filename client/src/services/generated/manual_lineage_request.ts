import type { ManualRelation } from './manual_relation'

export interface ManualLineageRequest {
  name: string
  description?: string
  asset_ids: number[]
  relations: ManualRelation[]
}
