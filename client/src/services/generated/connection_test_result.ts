import type { ConnectionWarehouse } from './connection_warehouse'
import type { ConnectionMetadataSample } from './connection_metadata_sample'

export interface ConnectionTestResult {
  warehouses?: ConnectionWarehouse[] | null
  selected_warehouse_id?: string | null
  catalogs_visible?: boolean | null
  metadata_samples?: ConnectionMetadataSample[]
  success: boolean
  checked_at: string
  server_version?: string | null
  latency_ms?: number | null
  sanitized_message?: string | null
  error_code?: "test_failed" | "rate_limited" | "extension_unavailable" | "protocol_incompatible" | "request_timeout" | "request_interrupted" | "authentication_failed" | "connection_unavailable" | "permission_denied" | "database_not_found" | "invalid_configuration" | "driver_unavailable" | "certificate_validation_failed" | "service_unavailable" | "account_locked" | "account_expired" | "unsupported_authentication" | null
}
