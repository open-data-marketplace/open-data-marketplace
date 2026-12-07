import type { DataProductDomainCount } from './data_product_domain_count'

export interface DataProductFacets {
  domains: DataProductDomainCount[]
  statuses: Record<string, number>
  types: Record<string, number>
  certifications: Record<string, number>
}
