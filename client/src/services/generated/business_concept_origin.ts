import type { SourceCollection } from './source_collection'
import type { BusinessOriginOwner } from './business_origin_owner'

export interface BusinessConceptOrigin {
  collection: SourceCollection
  data_domain: SourceCollection
  owner: BusinessOriginOwner
  archived: boolean
}
