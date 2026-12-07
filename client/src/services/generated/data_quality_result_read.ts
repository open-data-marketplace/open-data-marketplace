import type { JsonValue } from './json_value'

export interface DataQualityResultRead {
  id: number
  check_id: number
  execution_id: number
  outcome: "pass" | "warn" | "fail" | "error"
  record_status: "current" | "archived"
  measured_value: string | null
  measured_value_json: JsonValue | null
  threshold_json: JsonValue | null
  message: string | null
  executed_at: string
  external_result_id?: string | null
  data_timestamp?: string | null
  measured_unit?: string | null
  created_at: string
  execution_reference?: string | null
  execution_status?: "running" | "completed" | "failed" | "cancelled" | null
}
