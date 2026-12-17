import type { AssetRevision } from './asset_revision'

export interface AssetHistoryPage {
  items: AssetRevision[]
  fields: string[]
  more: boolean
}
