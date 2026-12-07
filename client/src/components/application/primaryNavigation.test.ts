import { describe, expect, it } from 'vitest'
import { primaryNavigationRoute } from './primaryNavigation'

describe('Marketplace catalogue navigation ownership', () => {
  // Stable route sections keep direct loads, related links and history on the same menu entry.
  it.each([
    ['discover', 'discover'],
    ['search?q=customer', 'discover'],
    ['search?type=business-terms', 'business-terms'],
    ['business-terms', 'business-terms'],
    ['tags', 'tags'],
    ['tags/5', 'tags'],
    ['sections', 'sections'],
    ['domains/11', 'domains'],
    ['admin/domains', 'domains'],
    ['application-domains/1/custodians', 'application-domains'],
    ['admin/application-domains', 'application-domains'],
    ['products/1', 'products'],
    ['products/create', 'products'],
    ['products/1/edit', 'products'],
    ['assets/425', 'assets'],
    ['assets/425/lineage', 'assets'],
    ['logical-data-models', 'logical-data-models'],
    ['business-rules?checks=true', 'business-rules'],
    ['logical-data-models/42/entities', 'logical-data-models'],
    ['data-quality', 'data-quality'],
    ['use-cases/2', 'use-cases'],
    ['use-cases/create', 'use-cases'],
    ['glossary/32', 'glossary'],
    ['glossary/32/graph', 'glossary'],
    ['glossary/32/business-terms/create', 'glossary'],
    ['business-terms/242', 'business-terms'],
    ['business-terms/242/edit', 'business-terms'],
    ['business-terms/242/relationships', 'business-terms'],
    ['classifications/PUBLIC', 'classifications'],
    ['critical-data-elements/13', 'critical-data-elements'],
    ['data-management-maturity?tab=definitions', 'data-management-maturity'],
    ['#products/1?tab=assets', 'products'],
    ['admin/technical-metadata/source-systems/5/history', 'source-systems'],
    ['admin/technical-metadata/source-systems', 'source-systems'],
  ])('%s belongs to %s', (route, section) => {
    expect(primaryNavigationRoute(route)).toBe(section)
  })

  // Pages without a catalogue parent must never select a misleading or invented destination.
  it.each([
    'users',
    'users/61',
    'requests',
    'my-tasks',
    'products-unavailable',
    'unknown',
    'constructor',
    'toString',
    '__proto__',
  ])('%s has no catalogue entry', (route) => {
    expect(primaryNavigationRoute(route)).toBeUndefined()
  })
})
