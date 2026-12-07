export interface DomainResponse {
  name: string
  description: string
  functional_owner_id: number
  icon: string | null
  parent_domain_id?: number | null
  id: number
}
