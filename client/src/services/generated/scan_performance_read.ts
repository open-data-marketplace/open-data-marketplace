import type { PerformancePhase } from './performance_phase'
import type { JsonValue } from './json_value'

export interface ScanPerformanceRead {
  schema_version?: number
  elapsed_seconds?: number | null
  execution_seconds?: number | null
  queue_seconds?: number | null
  worker_seconds?: number | null
  quota_seconds?: number | null
  cooldown_seconds?: number | null
  quota_database_seconds?: number | null
  scheduling_wait_upper_bound_seconds?: number | null
  effective_request_rate_min?: number | null
  effective_request_rate_max?: number | null
  http_seconds?: number | null
  requests?: number | null
  response_bytes?: number | null
  retries?: number | null
  sql_executions?: number | null
  sql_seconds?: number | null
  commits?: number | null
  commit_seconds?: number | null
  phases?: PerformancePhase[]
  settings?: Record<string, JsonValue> | null
  updated_at?: string | null
  availability?: string
}
