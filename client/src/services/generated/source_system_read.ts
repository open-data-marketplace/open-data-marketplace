export interface SourceSystemRead {
  id: number
  code: string
  name: string
  source_type: string
  environment: string | null
  is_active: boolean
  active_scan_policy_id?: number | null
  application_domain_id?: number | null
  application_domain_name?: string | null
  data_domain_id?: number | null
  data_domain_name?: string | null
  description: string | null
  external_url: string | null
  application_owner_id: number | null
  asset_count: number
  created_at: string
  updated_at: string
}
