import type { SearchCounts } from './search_counts'
import type { SearchResultItem } from './search_result_item'
import type { SearchFacets } from './search_facets'

export interface SearchResponse {
  query: string
  total: number
  counts: SearchCounts
  results: SearchResultItem[]
  facets: SearchFacets
}
