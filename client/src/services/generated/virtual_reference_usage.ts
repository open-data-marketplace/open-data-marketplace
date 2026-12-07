import type { SourceCollection } from './source_collection'

export interface VirtualReferenceUsage {
  collection_count?: number
  collections?: SourceCollection[]
}
