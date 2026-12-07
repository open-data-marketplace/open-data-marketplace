export interface LogicalImportModel {
  id: number
  name: string
  description: string | null
  data_domain_id: number | null
  application_domain_id: number | null
  data_domain_name: string | null
  application_domain_name: string | null
  can_set_data_domain: boolean
  can_set_application_domain: boolean
  can_delete?: boolean
}
