import type { SourceCollection } from './source_collection'
import type { BusinessOriginOwner } from './business_origin_owner'

export interface ReferenceCollectionContext {
  collection: SourceCollection
  data_domain: SourceCollection
  collection_owner: BusinessOriginOwner
}
