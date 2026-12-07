import type { Author } from './author'
import type { JsonValue } from './json_value'

export interface CommittedAddendumChange {
  actor: Author
  data_product_id: number
  table_asset_id?: number | null
  column_asset_id?: number | null
  operation: string
  before: JsonValue
  after: JsonValue
  reason: string
  timestamp: string
  resulting_revision_id: number
}
