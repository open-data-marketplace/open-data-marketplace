export interface DataQualityDatasetRead {
  id: number
  name: string
  qualified_name: string | null
  source_system_id: number | null
  source_system_name: string | null
  data_domain_id: number | null
  data_domain_name: string | null
  owner_id: number | null
  owner_name: string | null
  total_checks: number
  passed_checks: number
  warned_checks: number
  failed_checks: number
  error_checks: number
  missing_checks: number
  quality_status: "healthy" | "needs_attention" | "critical" | "not_assessed"
  last_scan_at: string | null
  last_scan_status: "completed" | "failed" | "cancelled" | "running" | "partially_succeeded" | "queued" | null
}
