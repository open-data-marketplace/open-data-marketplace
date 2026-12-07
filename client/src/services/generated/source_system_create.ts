export interface SourceSystemCreate {
  code: string
  name: string
  source_type: string
  description?: string | null
  environment?: string | null
  external_url?: string | null
  application_owner_id?: number | null
  data_domain_id?: number | null
  application_domain_id?: number | null
  is_active?: boolean
}
