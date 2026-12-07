import type { SourceCollection } from './source_collection'
import type { BusinessOriginOwner } from './business_origin_owner'
import type { BusinessTermReference } from './business_term_reference'
import type { BusinessTermUsage } from './business_term_usage'

export interface BusinessTermOverview {
  collection: SourceCollection
  data_domain: SourceCollection
  owner: BusinessOriginOwner
  related_terms: BusinessTermReference[]
  related_term_count: number
  usage: BusinessTermUsage
}
