import type { SourceLineageSettings } from './source_lineage_settings'
import type { LineageOutcome } from './lineage_outcome'
import type { RuntimeLineageOutcome } from './runtime_lineage_outcome'
import type { SqlWarehouseOutcome } from './sql_warehouse_outcome'
import type { JsonValue } from './json_value'

export interface SourceSystemSyncRunRead {
  submission_id?: number | null
  submission_outcome?: "created" | "coalesced" | "replayed" | null
  submission_message?: string | null
  lineage_snapshot?: SourceLineageSettings | null
  lineage_result?: LineageOutcome | null
  runtime_lineage_result?: RuntimeLineageOutcome | null
  sql_warehouse_result?: SqlWarehouseOutcome | null
  mapping_snapshot?: Record<string, JsonValue> | null
  id: number
  source_system_id: number
  trigger_type: "manual" | "scheduled" | "api"
  status: "queued" | "running" | "succeeded" | "partially_succeeded" | "failed" | "cancelled"
  scan_policy_id?: number | null
  job_kind?: string
  quality_metrics_json?: Record<string, number> | null
  diagnostics_json?: Record<string, JsonValue>[] | null
  inventory_complete?: boolean | null
  containers_discovered?: number
  containers_excluded?: number
  domain_conflicts?: number
  domain_changes?: number
  scope_json: Record<string, JsonValue> | null
  started_at: string | null
  completed_at: string | null
  heartbeat_at: string | null
  assets_discovered: number
  assets_created: number
  assets_updated: number
  assets_unchanged: number
  relationships_created: number
  attributes_updated: number
  assets_marked_missing: number
  databases_discovered: number
  schemas_discovered: number
  collections_discovered?: number
  fields_discovered?: number
  tables_discovered: number
  views_discovered: number
  columns_discovered: number
  error_code: string | null
  error_message: string | null
  created_at: string
  updated_at: string
}
