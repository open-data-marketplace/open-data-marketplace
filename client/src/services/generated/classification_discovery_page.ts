import type { ClassificationDiscoveryCounts } from './classification_discovery_counts'
import type { ClassifiedResultItem } from './classified_result_item'
import type { ClassificationDiscoveryFacets } from './classification_discovery_facets'

export interface ClassificationDiscoveryPage {
  query: string
  total: number
  counts: ClassificationDiscoveryCounts
  results: ClassifiedResultItem[]
  facets: ClassificationDiscoveryFacets
}
