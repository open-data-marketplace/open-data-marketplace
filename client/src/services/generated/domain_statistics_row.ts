export interface DomainStatisticsRow {
  users: number
  data_products: number
  use_cases: number
  glossaries: number
  business_terms: number
  data_use_contracts: number
  id: number
  name: string
  parent_domain_id: number | null
}
