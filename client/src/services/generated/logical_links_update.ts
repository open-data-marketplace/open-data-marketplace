export interface LogicalLinksUpdate {
  row_version: number
  business_term_id: number | null
  asset_id: number | null
  collection_id?: number | null
  database_id?: number | null
  schema_id?: number | null
}
