import type { TechnicalAssetCounts } from './technical_asset_counts'
import type { JsonValue } from './json_value'

export interface SourceAssetRead {
  id: number
  name: string
  description: string | null
  asset_type_code: string
  status: "active" | "deprecated" | "archived" | "missing"
  last_seen_at: string | null
  database_id?: number | null
  database_name?: string | null
  schema_id?: number | null
  schema_name?: string | null
  table_id?: number | null
  table_name?: string | null
  descendant_counts?: TechnicalAssetCounts
  attributes?: Record<string, JsonValue>
  metadata_json?: Record<string, JsonValue> | null
  row_count_estimated?: boolean | null
}
