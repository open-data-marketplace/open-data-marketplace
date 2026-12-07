import { describe, expect, it } from 'vitest'
import { searchResultRoute, type SearchEntityType } from './search'

describe('shared search detail routes', () => {
  // Typeahead and full results must agree, including the individual User profile identifier.
  it.each<[SearchEntityType | 'tag', string]>([
    ['data_product', 'products'],
    ['data_asset', 'assets'],
    ['business_term', 'business-terms'],
    ['critical_data_element', 'critical-data-elements'],
    ['glossary', 'glossary'],
    ['domain', 'domains'],
    ['use_case', 'use-cases'],
    ['user', 'users'],
    ['tag', 'tags'],
    ['business_rule', 'business-rules'],
  ])('%s opens its existing stable-ID detail page', (entity_type, route) => {
    expect(searchResultRoute({ entity_type, id: 42 })).toBe(`${route}/42`)
  })
})

it('opens a Collection in the Business layer while ordinary Glossaries keep their route', () => {
  expect(searchResultRoute({ entity_type: 'glossary', entity_subtype: 'collection', id: 69 })).toBe(
    'business-layer/collections/69',
  )
  expect(searchResultRoute({ entity_type: 'glossary', entity_subtype: null, id: 42 })).toBe(
    'glossary/42',
  )
})

// Parent Model identity must survive both full results and suggestions.
it.each([
  ['logical_entity', 'entities'],
  ['logical_attribute', 'attributes'],
] as const)('opens the exact %s inside its Model', (entity_type, section) => {
  expect(searchResultRoute({ entity_type, id: 42, logical_model_id: 7 })).toBe(
    `logical-data-models/7/${section}/42`,
  )
})
it('opens a Model in its existing Entities workspace', () => {
  expect(searchResultRoute({ entity_type: 'logical_data_model', id: 7 })).toBe(
    'logical-data-models/7/entities',
  )
})

// Registry coverage is enforced against generated API types by satisfies Record<SearchEntityType, ...>.
it('registers unique scopes and count fields with a usable route and layout for every family', async () => {
  const { searchTypes, searchCategories, searchScopes, searchCategory } = await import('./search')
  expect(new Set(searchTypes.map((type) => searchCategories[type].slug)).size).toBe(
    searchTypes.length,
  )
  expect(new Set(searchTypes.map((type) => searchCategories[type].count)).size).toBe(
    searchTypes.length,
  )
  expect(new Set(searchScopes.map((scope) => scope.value)).size).toBe(searchTypes.length)
  for (const entity_type of searchTypes) {
    const category = searchCategory(entity_type)
    expect(category.label.trim()).not.toBe('')
    expect(['rows', 'compact']).toContain(category.presentation)
    expect(new Set(category.filters).size).toBe(category.filters.length)
    const route = searchResultRoute({ entity_type, id: 42, logical_model_id: 7 })
    expect(route).not.toMatch(/[{}]|undefined/)
    expect(route).toContain('42')
  }
})

it('keeps Discover scope aliases and scoped Asset filter capabilities explicit', async () => {
  // Registry consolidation must preserve old bookmarks and the extra governance context available to Tags.
  const { searchScopes, supportsSearchFilter } = await import('./search')
  expect(searchScopes.find((scope) => scope.entityType === 'data_product')?.value).toBe('products')
  expect(searchScopes.find((scope) => scope.entityType === 'business_term')?.value).toBe('terms')
  expect(searchScopes.find((scope) => scope.entityType === 'user')).toMatchObject({
    value: 'owners',
    label: 'Owners',
  })
  expect(supportsSearchFilter('data_asset', 'domain')).toBe(false)
  expect(supportsSearchFilter('data_asset', 'domain', true)).toBe(true)
  expect(supportsSearchFilter('data_asset', 'applicationDomain', true)).toBe(false)
  expect(supportsSearchFilter('logical_attribute', 'applicationDomain')).toBe(true)
  expect(supportsSearchFilter('business_rule', 'applicationDomain')).toBe(false)
})
