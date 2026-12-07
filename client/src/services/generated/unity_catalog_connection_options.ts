export interface UnityCatalogConnectionOptions {
  protocol?: "http" | "https"
  authentication?: "none" | "bearer"
  scan_all_catalogs?: boolean
  import_runtime_lineage?: boolean
  sql_warehouse_id?: string | null
  sql_enrichment_enabled?: boolean
  sql_structural_metadata?: boolean
  sql_constraints?: boolean
  sql_tags?: boolean
  sql_privileges?: boolean
  sql_view_definitions?: boolean
  sql_table_lineage?: boolean
  sql_column_lineage?: boolean
  sql_audit?: boolean
  sql_volume_files?: boolean
  sql_lineage_lookback_days?: number
  sql_audit_lookback_days?: number
  sql_audit_retention_days?: number
  sql_statement_timeout_seconds?: number
  sql_maximum_rows?: number
  sql_file_maximum_depth?: number
  sql_file_maximum_files?: number
  include_view_definitions?: boolean
  include_volumes?: boolean
  quota_group?: string | null
  request_starts_per_second?: number | null
}
