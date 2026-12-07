import type { JsonValue } from './json_value'
import type { RuntimeLineageOutcome } from './runtime_lineage_outcome'
import type { LineageOutcome } from './lineage_outcome'
import type { SqlWarehouseOutcome } from './sql_warehouse_outcome'
import type { ScanDiagnosticRead } from './scan_diagnostic_read'

export interface ScanHistoryRead {
  id: number
  source_system_id: number
  run_id: number | null
  operation: "metadata_scan" | "catalog_listing" | "quality_scan" | "lineage_extraction"
  origin: string
  requested_by_id: number | null
  requester_label?: string | null
  correlation_id: string | null
  connector_type: string
  configuration_revision: string | null
  application_revision: string | null
  context: Record<string, JsonValue>
  status: "queued" | "running" | "succeeded" | "partially_succeeded" | "failed" | "cancelled"
  requested_at: string
  started_at: string | null
  completed_at: string | null
  queue_seconds: number | null
  execution_seconds: number | null
  inventory_complete: boolean | null
  counts: Record<string, number>
  effective_scope: Record<string, JsonValue> | null
  no_op_reason: string | null
  error_code: string | null
  message: string | null
  action: string | null
  errors: number | null
  warnings: number | null
  runtime_lineage_result?: RuntimeLineageOutcome | null
  lineage_result?: LineageOutcome | null
  sql_warehouse_result?: SqlWarehouseOutcome | null
  diagnostics: ScanDiagnosticRead[]
}
