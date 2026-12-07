import { request } from './auth'
import type { SearchResultItem } from './generated/search_result_item'
import type { SearchResponse } from './generated/search_response'
import type { ClassificationDiscoveryCounts } from './generated/classification_discovery_counts'

export type SearchEntityType = SearchResultItem['entity_type']
// Each category declares its presentation and capabilities next to its stable navigation identity.
export type SearchFilter = 'domain' | 'applicationDomain' | 'sourceSystem' | 'owner' | 'status'
type SearchCountKey = keyof (SearchResponse['counts'] & ClassificationDiscoveryCounts)
interface SearchCategory<Count extends SearchCountKey = SearchCountKey> {
  slug: string
  label: string
  count: Count
  detail: `${string}{id}${string}`
  filters: readonly SearchFilter[]
  presentation: 'rows' | 'compact'
  taggable: boolean
  scope?: string
  scopeLabel?: string
  catalogueFilters?: readonly SearchFilter[]
}
// Related families share capability defaults, while every category must provide its own identity and route.
const owned = {
  filters: ['domain', 'owner', 'status'],
  presentation: 'rows',
  taggable: true,
} as const
const logical = {
  filters: ['domain', 'applicationDomain', 'status'],
  presentation: 'rows',
  taggable: false,
} as const
export const searchCategories = {
  data_asset: {
    slug: 'data-assets',
    label: 'Data assets',
    count: 'data_assets',
    detail: 'assets/{id}',
    filters: ['applicationDomain', 'sourceSystem', 'status'],
    catalogueFilters: ['domain', 'sourceSystem', 'status'],
    presentation: 'rows',
    taggable: true,
  },
  data_product: {
    ...owned,
    slug: 'data-products',
    scope: 'products',
    label: 'Data products',
    count: 'data_products',
    detail: 'products/{id}',
  },
  business_term: {
    ...owned,
    slug: 'business-terms',
    scope: 'terms',
    label: 'Business terms',
    count: 'business_terms',
    detail: 'business-terms/{id}',
  },
  critical_data_element: {
    ...owned,
    slug: 'critical-data-elements',
    label: 'Critical data elements',
    count: 'critical_data_elements',
    detail: 'critical-data-elements/{id}',
  },
  domain: {
    slug: 'domains',
    label: 'Domains',
    count: 'domains',
    detail: 'domains/{id}',
    filters: ['domain', 'owner'],
    presentation: 'compact',
    taggable: false,
  },
  use_case: {
    ...owned,
    slug: 'use-cases',
    label: 'Use cases',
    count: 'use_cases',
    detail: 'use-cases/{id}',
    presentation: 'compact',
  },
  glossary: {
    slug: 'glossaries',
    label: 'Glossaries',
    count: 'glossaries',
    detail: 'glossary/{id}',
    filters: ['domain', 'owner'],
    presentation: 'compact',
    taggable: true,
  },
  user: {
    slug: 'users',
    scope: 'owners',
    scopeLabel: 'Owners',
    label: 'Users',
    count: 'users',
    detail: 'users/{id}',
    filters: ['domain'],
    presentation: 'compact',
    taggable: false,
  },
  logical_data_model: {
    ...logical,
    slug: 'logical-data-models',
    label: 'Logical Data Models',
    count: 'logical_data_models',
    detail: 'logical-data-models/{id}/entities',
  },
  logical_entity: {
    ...logical,
    slug: 'logical-entities',
    label: 'Logical Entities',
    count: 'logical_entities',
    detail: 'logical-data-models/{logical_model_id}/entities/{id}',
  },
  logical_attribute: {
    ...logical,
    slug: 'logical-attributes',
    label: 'Logical Attributes',
    count: 'logical_attributes',
    detail: 'logical-data-models/{logical_model_id}/attributes/{id}',
  },
  business_rule: {
    ...owned,
    slug: 'business-rules',
    label: 'Business Rules',
    count: 'business_rules',
    detail: 'business-rules/{id}',
    taggable: false,
  },
} satisfies Record<SearchEntityType, SearchCategory<keyof SearchResponse['counts']>>
// Tags participate only in scoped Classification discovery, not ordinary global search.
const tagCategory = {
  slug: 'tags',
  label: 'Tags',
  count: 'tags',
  detail: 'tags/{id}',
  filters: ['domain', 'status'],
  presentation: 'rows',
  taggable: false,
} satisfies SearchCategory<'tags'>
export function searchCategory(type: SearchEntityType | 'tag'): SearchCategory {
  // Scoped and global results resolve labels, count fields and navigation from the same metadata.
  return type === 'tag' ? tagCategory : searchCategories[type]
}
export function supportsSearchFilter(
  type: SearchEntityType | 'tag',
  filter: SearchFilter,
  catalogue = false,
): boolean {
  // Scoped Asset discovery uses its existing governance context without exposing unsupported global filters.
  const category = searchCategory(type)
  return (catalogue ? (category.catalogueFilters ?? category.filters) : category.filters).includes(
    filter,
  )
}
// Existing Discover aliases remain valid in saved landing-page URLs.
export const searchTypes = Object.keys(searchCategories) as SearchEntityType[]
export const searchRouteSlugs = Object.fromEntries(
  searchTypes.map((type) => [type, searchCategories[type].slug]),
) as Record<SearchEntityType, string>
export const searchScopes = searchTypes.map((type) => {
  // Three historic scope aliases retain their original value and reader-facing label.
  const category = searchCategory(type)
  return {
    value: category.scope ?? category.slug,
    label: category.scopeLabel ?? category.label,
    entityType: type,
  }
})
export const searchScopeTypes = Object.fromEntries(
  searchScopes.map((option) => [option.value, option.entityType]),
) as Record<string, SearchEntityType>

export type { SearchResponse } from './generated/search_response'
export type { SearchResultItem } from './generated/search_result_item'
export type { SearchFilterOption } from './generated/search_filter_option'
export type { SearchStatusOption } from './generated/search_status_option'

export function isCollectionSearchResult(item: {
  entity_type: SearchEntityType | 'tag'
  entity_subtype?: string | null
}): boolean {
  // Collections share Glossary storage but retain their Business layer navigation identity.
  return item.entity_type === 'glossary' && item.entity_subtype === 'collection'
}

export function searchResultRoute(
  item: Pick<SearchResultItem, 'id' | 'logical_model_id'> & {
    entity_type: SearchEntityType | 'tag'
    entity_subtype?: SearchResultItem['entity_subtype']
  },
): string {
  // Registered templates preserve exact Model/concept identities in both suggestions and full results.
  if (isCollectionSearchResult(item)) return `business-layer/collections/${item.id}`
  return searchCategory(item.entity_type)
    .detail.replace('{id}', String(item.id))
    .replace('{logical_model_id}', String(item.logical_model_id))
}
export function searchSuggestions(
  query: string,
  entityType?: SearchEntityType,
  signal?: AbortSignal,
): Promise<SearchResultItem[]> {
  // Authentication transport chooses the matching public-safe projection for anonymous visitors.
  const params = new URLSearchParams({ q: query, limit: '4' })
  if (entityType) params.set('entity_type', entityType)
  return request(`/search/suggestions?${params}`, 'GET', undefined, undefined, signal)
}
