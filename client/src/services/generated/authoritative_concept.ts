import type { SourceCollection } from './source_collection'
import type { BusinessOriginOwner } from './business_origin_owner'

export interface AuthoritativeConcept {
  id: number
  name: string
  definition: string
  collection: SourceCollection
  data_domain: SourceCollection
  owner: BusinessOriginOwner
  status: "draft" | "published"
  published_version: number | null
}
