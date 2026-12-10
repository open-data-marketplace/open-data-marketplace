import type { ExternalApplicationTokenRead } from './external_application_token_read'

export interface ExternalApplicationRead {
  id: number
  name: string
  description: string
  domain_id: number | null
  enabled: boolean
  scan_permissions?: ("catalog_scan_scope_read" | "catalog_scan_submit" | "catalog_scan_job_read" | "data_quality_mapping_read" | "data_quality_scan_submit" | "data_quality_scan_job_read" | "data_quality_check_read" | "data_quality_check_create" | "data_quality_result_read" | "data_quality_result_publish")[]
  api_permissions?: string[]
  access?: "data_product_publication"
  tokens: ExternalApplicationTokenRead[]
  created_at: string
  updated_at: string
}
