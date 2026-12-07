import { describe, expect, it } from 'vitest'
import { marketplacePageLayout } from './marketplaceLayouts'

describe('Marketplace page geometry selection', () => {
  it('uses the entity detail layout for immutable Business Rule snapshots', () => {
    // Rule details share the same page geometry as other governed entity records.
    expect(marketplacePageLayout('business-rules/7')).toEqual({ container: 'wide', family: 'C' })
  })
  it.each([
    'users',
    'admin/application-domains',
    'products/create',
    'products/7',
    'application-domains/1',
    'domains/12',
    'business-terms/242',
    'discover',
  ])('uses the wide container for ordinary pages and form shells: %s', (route) => {
    expect(marketplacePageLayout(route).container).toBe('wide')
  })
  it('caps Ask the agent at the shared wide width without changing its layout family', () => {
    expect(marketplacePageLayout('ask-the-agent')).toEqual({ container: 'wide', family: 'E' })
  })
  it.each(['assets/420/lineage/create', '#assets/2353/lineage/create'])(
    'caps lineage creation at the same shared width as the Asset page: %s',
    (route) => {
      expect(marketplacePageLayout(route)).toEqual({ container: 'wide', family: 'E' })
      expect(marketplacePageLayout(route).container).toBe(
        marketplacePageLayout('assets/2353').container,
      )
    },
  )
  it.each([
    'products',
    'assets',
    'domains',
    'application-domains',
    'use-cases',
    'business-terms',
    'business-rules',
    'classifications',
    'tags',
    'glossary/32',
    'critical-data-elements',
    'admin/technical-metadata/source-systems',
    'admin/technical-metadata/source-systems/create',
    'data-use-contracts',
    'admin/data-use-contracts',
    'requests',
    'my-tasks',
    'data-management-maturity',
    'users',
  ])('gives dense catalogue browsing a wide container: %s', (route) => {
    // Route selection keeps separate photographic header and body containers in the same width scope.
    expect(marketplacePageLayout(route)).toEqual({ container: 'wide', family: 'B' })
  })
  it.each([
    'search?q=customer',
    'business-terms/242/relationships',
    'logical-data-models/23/diagram',
    'logical-data-models/23/ai-mapper?analysis=7',
    'logical-data-models/23/entities',
    'logical-data-models/23/entities/11',
    'logical-data-models/23/entities/11/edit',
    'logical-data-models/23/attributes/31/edit',
    'logical-data-models/23/attributes/31',
    'logical-data-models/23/attributes?entity=11',
  ])('keeps specialised content within the shared page width: %s', (route) => {
    // Search and graph tools keep their content family while sharing the same outer page cap.
    expect(marketplacePageLayout(route)).toEqual({ container: 'wide', family: 'E' })
  })
  it.each(['tags/5', '#tags/5', '#tags/5?type=data-assets&domain_ids=7'])(
    'caps Tag discovery at the same width as glossary browsing: %s',
    (route) => {
      expect(marketplacePageLayout(route)).toEqual({
        container: marketplacePageLayout('glossary/12').container,
        family: 'E',
      })
    },
  )
  it.each([
    'classifications/public',
    '#classifications/PUBLIC',
    '#classifications/internal?type=data-assets',
    'classifications/confidential',
    'classifications/highly-confidential',
  ])('caps classification discovery at the same width as glossary browsing: %s', (route) => {
    expect(marketplacePageLayout(route)).toEqual({
      container: marketplacePageLayout('glossary/12').container,
      family: 'E',
    })
  })
  it('keeps source technical tables wide without mistaking their relationship tab for a vocabulary graph', () => {
    // Source context stays on the left and its ordinary tables keep a bounded technical page width.
    expect(
      marketplacePageLayout('admin/technical-metadata/source-systems/2/relationships'),
    ).toEqual({ container: 'wide', family: 'D' })
    expect(marketplacePageLayout('business-terms/242')).toEqual({ container: 'wide', family: 'C' })
    expect(marketplacePageLayout('domains/1')).toEqual({ container: 'wide', family: 'C' })
  })
  it('aligns glossary relationships and graphs with the shared detail page width', () => {
    // Graph navigation keeps its workspace family while sharing the glossary's capped content width.
    expect(marketplacePageLayout('glossary/32/relationships')).toEqual({
      container: 'wide',
      family: 'E',
    })
    for (const route of ['glossary/9/graph', '#glossary/32/graph?term=11']) {
      expect(marketplacePageLayout(route)).toEqual({
        container: marketplacePageLayout('assets/2353').container,
        family: 'E',
      })
    }
  })
})
