import type { DataQualityResultRead } from './data_quality_result_read'

export interface DataQualityExecutionRead {
  id: number
  provider: string
  external_instance: string | null
  external_execution_id: string | null
  execution_status: "running" | "completed" | "failed" | "cancelled"
  execution_kind?: "unspecified" | "reported_run" | "observation"
  started_at: string
  completed_at: string | null
  error_message: string | null
  created_at: string
  results?: DataQualityResultRead[]
  total_checks?: number
  passed_checks?: number
  warned_checks?: number
  failed_checks?: number
  error_checks?: number
}
