import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import {
  Package,
  Lightbulb,
  Database,
  BookOpen,
  ShieldCheck,
  Network,
  Blocks,
  Tag,
  Shield,
  BadgeCheck,
  ScrollText,
  ChartNoAxesCombined,
  Table2,
  FileChartColumn,
  Shapes,
} from '@lucide/vue'
import EntityIcon from './EntityIcon.vue'
import { entitySvgPaths, entitySvgMask } from './entitySvg'
import MarketplacePageHeader from './MarketplacePageHeader.vue'
import {
  ENTITY_VISUALS,
  ENTITY_ALIASES,
  PRIMARY_ENTITY_TYPES,
  entityVisual,
  entityVisualTokens,
  externalEntityType,
  entityForRoute,
  type EntityIdentity,
} from './entityVisuals'

// Explicit expectations protect the public visual contract, rather than mirroring the registry dynamically.
const expected = {
  data_product: ['package', Package],
  use_case: ['lightbulb', Lightbulb],
  data_asset: ['database', Database],
  glossary: ['book-open', BookOpen],
  critical_data_element: ['shield-check', ShieldCheck],
  data_domain: ['network', Network],
  application_domain: ['blocks', Blocks],
  tag: ['tag', Tag],
  classification: ['shield', Shield],
} as const

describe('Marketplace entity identity contract', () => {
  it('shares Shapes across Business layer routes, headings and graph geometry', () => {
    // Business layer identity changes everywhere without replacing Object, Attribute or physical Asset icons.
    expect(entityVisual('business_layer').component).toBe(Shapes)
    expect(entityVisual('business-layer').icon).toBe('shapes')
    expect(entityForRoute('#business-layer')).toBe('business_layer')
    const icon = mount(EntityIcon, { props: { entityType: 'business_layer', variant: 'soft' } })
    expect(icon.findComponent(Shapes).exists()).toBe(true)
    expect(icon.attributes('style')).toContain('light-dark(var(--green-700), var(--green-100))')
    expect(entitySvgPaths('business_layer')).toContain('<circle')
    expect(entitySvgPaths('business_layer')).toContain('<rect')
    expect(entitySvgMask('business_layer')).toContain('data:image/svg+xml')
    expect(entityVisual('business_object').icon).toBe('box')
    expect(entityVisual('business_attribute').icon).toBe('list-filter')
    expect(entityVisual('data_asset').icon).toBe('database')
  })
  it('registers exactly the nine required primary identities with installed Lucide glyphs', () => {
    expect([...PRIMARY_ENTITY_TYPES].sort()).toEqual(Object.keys(expected).sort())
    for (const type of PRIMARY_ENTITY_TYPES) {
      expect(entityVisual(type).icon).toBe(expected[type][0])
      expect(entityVisual(type).component).toBe(expected[type][1])
      expect(entityVisual(type).label.length).toBeGreaterThan(0)
      expect(entityVisual(type).plural.length).toBeGreaterThan(0)
    }
  })
  it('round trips every explicit boundary alias without competing identities', () => {
    for (const [alias, canonical] of Object.entries(ENTITY_ALIASES)) {
      expect(externalEntityType(alias)).toBe(canonical)
      expect(entityVisual(alias as EntityIdentity)).toBe(ENTITY_VISUALS[canonical])
    }
    expect(externalEntityType('toString')).toBe('unknown')
    expect(externalEntityType(null)).toBe('unknown')
    expect(externalEntityType('unrecognized-provider')).toBe('unknown')
    expect(() => entityVisual('unregistered-internal' as EntityIdentity)).toThrow(
      'Unregistered Marketplace entity type',
    )
  })
  it('resolves real route hierarchy, never guessed labels or data requests', () => {
    expect(entityForRoute('#admin/application-domains/7')).toBe('application_domain')
    expect(entityForRoute('#business-terms/12?tab=relationships')).toBe('business_term')
    expect(entityForRoute('#products/11')).toBe('data_product')
    expect(entityForRoute('#logical-data-models/11/entities')).toBe('logical_data_model')
    expect(entityForRoute('#business-rules?checks=true')).toBe('business_rule')
    expect(entityForRoute('#discover')).toBeUndefined()
    expect(entityForRoute('#toString')).toBeUndefined()
  })
  for (const type of PRIMARY_ENTITY_TYPES) {
    it(`renders accessible semantic identity and theme tokens: ${type}`, () => {
      const decorative = mount(EntityIcon, { props: { entityType: type, variant: 'soft' } })
      expect(decorative.attributes('aria-hidden')).toBe('true')
      expect(decorative.attributes('aria-label')).toBeUndefined()
      expect(decorative.attributes('data-entity-icon')).toBe(expected[type][0])
      expect(decorative.attributes('style')).toContain(
        `var(--entity-${ENTITY_VISUALS[type].token}-color)`,
      )
      expect(decorative.attributes('style')).toContain(
        `var(--entity-${ENTITY_VISUALS[type].token}-background)`,
      )
      const meaningful = mount(EntityIcon, { props: { entityType: type, decorative: false } })
      expect(meaningful.attributes('role')).toBe('img')
      expect(meaningful.attributes('aria-label')).toBe(ENTITY_VISUALS[type].label)
      expect(meaningful.find('svg').attributes('focusable')).toBe('false')
    })
  }
  for (const size of ['xs', 'sm', 'md', 'lg', 'xl'] as const)
    it(`uses the shared ${size} size token`, () => {
      const icon = mount(EntityIcon, { props: { entityType: 'tag', size } })
      expect(icon.attributes('style')).toContain(`var(--entity-icon-${size})`)
    })
  // Record icons preserve the physical kind without changing other Marketplace identities.
  it.each([
    ['Table', Table2],
    ['Schemas', Database],
    ['Database', Database],
    ['Report', FileChartColumn],
  ] as const)('shows the physical glyph for a %s Asset', (assetType, glyph) => {
    const icon = mount(EntityIcon, { props: { entityType: 'data_asset', assetType } })
    expect(icon.findComponent(glyph).exists()).toBe(true)
    expect(icon.attributes('style')).toContain('var(--entity-data-asset-color)')
    expect(icon.attributes('aria-hidden')).toBe('true')
    const product = mount(EntityIcon, { props: { entityType: 'data_product', assetType } })
    expect(product.findComponent(Package).exists()).toBe(true)
  })
  it('labels unknown external identity intentionally', () => {
    const icon = mount(EntityIcon, { props: { entityType: 'unknown', decorative: false } })
    expect(icon.attributes('aria-label')).toBe('Unknown entity type')
    expect(icon.attributes('data-entity-icon')).toBe('circle-help')
  })
  for (const family of [
    'product',
    'use-case',
    'asset',
    'glossary',
    'critical-data-element',
    'domain',
    'application-domain',
    'tag',
    'classification',
    'data-quality',
    'data-use-contract',
    'data-management-maturity',
  ] as const)
    it(`obtains ${family} heading identity from the contract`, () => {
      const header = mount(MarketplacePageHeader, {
        props: { heroFamily: family, title: 'Collection' },
      })
      expect(header.getComponent(EntityIcon).attributes('data-entity-icon')).toBe(
        entityVisual(family).icon,
      )
    })
})

describe('Data Management Maturity identity', () => {
  it('shares an analytical icon and themed indigo accent across navigation and headings', () => {
    expect(entityVisual('data_management_maturity').component).toBe(ChartNoAxesCombined)
    expect(entityVisual('data-management-maturity').icon).toBe('chart-no-axes-combined')
    expect(entityVisualTokens('data-management-maturity').color).toBe(
      'var(--entity-application-domain-color)',
    )
    expect(entityForRoute('#data-management-maturity')).toBe('data_management_maturity')
  })
})

describe('Data Quality capability identity', () => {
  it('uses the dedicated badge-check icon and its semantic identity token', () => {
    expect(entityVisual('data_quality').icon).toBe('badge-check')
    expect(entityVisual('data-quality').component).toBe(BadgeCheck)
    expect(entityVisualTokens('data_quality').color).toBe('var(--entity-data-asset-color)')
    expect(entityForRoute('#data-quality')).toBe('data_quality')
  })

  describe('Data Use Contract identity', () => {
    it('shares its scroll icon and semantic colors across catalogue and personal routes', () => {
      expect(entityVisual('data_use_contract').component).toBe(ScrollText)
      expect(entityVisual('data-use-contracts').icon).toBe('scroll-text')
      expect(entityVisualTokens('data-use-contract')).toEqual({
        color: 'var(--entity-data-use-contract-color)',
        background: 'var(--entity-data-use-contract-background)',
        primary: 'var(--entity-data-use-contract-primary)',
      })
      for (const route of [
        '#data-use-contracts',
        '#data-use-contracts/12',
        '#admin/data-use-contracts',
        '#requests',
        '#my-tasks',
      ])
        expect(entityForRoute(route)).toBe('data_use_contract')
    })
  })
})

it('prevents duplicate primary-entity icon dispatchers in feature components', () => {
  // Vite's existing raw-source support keeps the architecture check browser-type-safe and lightweight.
  const sources = import.meta.glob<string>('../**/*.vue', {
    query: '?raw',
    import: 'default',
    eager: true,
  })
  for (const [filename, text] of Object.entries(sources)) {
    if (!filename.endsWith('AssetTypesAdminPage.vue'))
      expect(text, filename).not.toMatch(/getDataProductIcon\(/)
    expect(text, filename).not.toMatch(/function (?:typeIcon|entityIcon)\(/)
    expect(text, filename).not.toMatch(/<EntityIconBadge[^>]*:icon="(?:Gem|Lightbulb)"/)
  }
})

describe('graph identity adapters', () => {
  it('reuses the same installed glyph geometry for DOM-free D3 nodes', () => {
    // Graph adapters must not carry a second icon catalogue or retain temporary mounted components.
    for (const type of PRIMARY_ENTITY_TYPES) {
      const mounted = mount(EntityIcon, { props: { entityType: type } })
      expect(entitySvgPaths(type)).toBe(mounted.get('svg').element.innerHTML)
      expect(entitySvgPaths(type)).toBe(entitySvgPaths(type))
      mounted.unmount()
    }
  })
  it('provides a reusable vector mask without changing VueFlow node handles', () => {
    // Technical previews use the very same Data Asset geometry as ordinary entity cards.
    const mask = entitySvgMask('data_asset')
    expect(mask).toContain('data:image/svg+xml,')
    expect(decodeURIComponent(mask)).toContain(entitySvgPaths('data_asset'))
    expect(entitySvgMask('data_asset')).toBe(mask)
  })
})
