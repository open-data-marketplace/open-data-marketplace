import type { SearchFilterOption } from './search_filter_option'
import type { SearchStatusOption } from './search_status_option'

export interface SearchFacets {
  application_domains?: SearchFilterOption[]
  domains: SearchFilterOption[]
  source_systems: SearchFilterOption[]
  owners: SearchFilterOption[]
  statuses: SearchStatusOption[]
}
