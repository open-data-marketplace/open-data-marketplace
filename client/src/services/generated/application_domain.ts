export interface ApplicationDomain {
  name: string
  description: string
  application_domain_owner_id: number
  parent_application_domain_id?: number | null
  id: number
}
