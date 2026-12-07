import { mount } from '@vue/test-utils'
import { compileStyle, parse } from '@vue/compiler-sfc'
import { describe, expect, it } from 'vitest'
import EntityHero from './EntityHero.vue'
import MarketplacePageHeader from './MarketplacePageHeader.vue'
import headerSource from './MarketplacePageHeader.vue?raw'
import heroSource from './EntityHero.vue?raw'
import { heroFamilies } from './heroFamilies'
import { ENTITY_VISUALS, entityVisualTokens, externalEntityType } from './entityVisuals'
import tagArtwork from '../../assets/hero-tag-calm.svg?raw'
import classificationArtwork from '../../assets/hero-classification-calm.svg?raw'

describe('Marketplace hero presentation', () => {
  it('keeps the manual dark artwork selector intact when Vue scopes the shared hero styles', () => {
    // A truncated global selector would leave the light subject palette in manual dark mode.
    const { descriptor } = parse(heroSource)
    const compiled = compileStyle({
      source: descriptor.styles[0].content,
      filename: 'EntityHero.vue',
      id: 'data-v-hero-test',
      scoped: true,
    })
    expect(compiled.errors).toEqual([])
    expect(compiled.code).toContain(
      ":root[data-theme='dark'] .entity-hero[data-hero-artwork='calm']:not(.entity-hero--embedded)",
    )
    expect(compiled.code).toContain('var(--entity-hero-image-dark)')
  })

  it('compiles the matching browse and detail icon tints without affecting metadata or dark mode', () => {
    // Vue global selectors must compile separately so neither header treatment is discarded.
    const { descriptor } = parse(headerSource)
    const compiled = compileStyle({
      source: descriptor.styles[0].content,
      filename: 'MarketplacePageHeader.vue',
      id: 'data-v-header-test',
      scoped: true,
    })
    expect(compiled.errors).toEqual([])
    const tintRules = compiled.code.match(
      /[^{}]+\{[^{}]*--entity-icon-background-override:[^{}]*\}/g,
    )
    expect(tintRules).toHaveLength(1)
    const rule = tintRules![0]
    const selectors = rule
      .slice(0, rule.indexOf('{'))
      .replace(/\/\*[\s\S]*?\*\//g, '')
      .replace(/\s+/g, ' ')
      .trim()
    expect(selectors.split(',').map((selector) => selector.trim())).toEqual([
      ":root:not([data-theme='dark']) .marketplace-page-header[data-header-variant='banner'][data-entity-theme] .marketplace-page-header__leading",
      ":root:not([data-theme='dark']) .marketplace-page-header[data-entity-emphasis='detail'][data-entity-theme] .entity-hero-icon",
    ])
    expect(rule).toMatch(
      /color-mix\(\s*in srgb,\s*var\(--entity-accent-color\) 15%,\s*var\(--bg-surface\)/,
    )
  })

  it.each([
    ['tag', tagArtwork, '0 0 960 360'],
    ['classification', classificationArtwork, '0 0 960 360'],
  ] as const)(
    'uses text-free graphical artwork for %s without changing its identity',
    (family, artwork, viewBox) => {
      const wrapper = mount(EntityHero, { props: { family, bleed: true, size: 'compact' } })
      expect(wrapper.attributes('data-hero-variant')).toBe('graphical')
      expect(wrapper.attributes('data-hero-artwork')).toBe('calm')
      expect(wrapper.attributes('style')).toContain(heroFamilies[family].image)
      expect(wrapper.classes()).toContain('entity-hero--bleed')
      const image = new DOMParser().parseFromString(artwork, 'image/svg+xml')
      expect(image.querySelector('parsererror')).toBeNull()
      expect(image.querySelector('text, foreignObject, image, script')).toBeNull()
      expect(image.documentElement.getAttribute('viewBox')).toBe(viewBox)
      wrapper.unmount()
    },
  )

  it('gives vocabulary, semantic structure and data concerns distinct overview artwork', () => {
    // Separate catalogue subjects must not fall back to a shared photo or a blank hero.
    const families = ['glossary', 'business-term', 'business-layer', 'data-issue'] as const
    expect(new Set(families.map((family) => heroFamilies[family].image)).size).toBe(4)
    for (const family of families) {
      const wrapper = mount(EntityHero, { props: { family } })
      expect(wrapper.attributes('style')).toContain(`hero-${family}-calm.svg`)
      expect(wrapper.attributes('data-hero-variant')).not.toBe('neutral')
      wrapper.unmount()
    }
  })

  it('derives every hero accent from its established icon identity', () => {
    // Related subjects share their existing identity instead of acquiring an independent page palette.
    for (const family of Object.keys(heroFamilies) as (keyof typeof heroFamilies)[]) {
      const wrapper = mount(EntityHero, { props: { family } })
      expect(wrapper.attributes('data-entity-theme')).toBe(externalEntityType(family))
      expect(wrapper.attributes('style')).toContain(
        `--entity-accent-color: ${entityVisualTokens(family).color}`,
      )
      expect(wrapper.attributes('data-entity-emphasis')).toBe('overview')
    }
  })

  it('keeps themed workflow headers compact and preserves action ownership', () => {
    // Contract detail keeps its workflow header and action while sharing the catalogue identity.
    const wrapper = mount(MarketplacePageHeader, {
      props: { entityType: 'data_use_contract', variant: 'entity', showBrandStatement: false },
      slots: { identity: '<h1>Data use contract</h1>', action: '<button>Review request</button>' },
    })
    expect(wrapper.find('.entity-hero').exists()).toBe(false)
    expect(wrapper.attributes('data-entity-theme')).toBe('data_use_contract')
    expect(wrapper.attributes('data-entity-emphasis')).toBe('detail')
    expect(wrapper.attributes('style')).toContain(
      `var(--entity-${ENTITY_VISUALS.data_use_contract.token}-color)`,
    )
    expect(wrapper.get('button').text()).toBe('Review request')
    expect(wrapper.get('button').attributes('style')).toBeUndefined()
  })

  it('replaces technical detail artwork with a quiet subject surface', () => {
    const wrapper = mount(MarketplacePageHeader, {
      props: {
        heroFamily: 'asset',
        heroSize: 'standard',
        variant: 'technical',
        entityEmphasis: 'detail',
      },
    })
    expect(wrapper.attributes('data-entity-emphasis')).toBe('detail')
    expect(wrapper.attributes('data-hero-size')).toBe('standard')
    expect(wrapper.attributes('data-hero-variant')).toBe('neutral')
    expect(wrapper.attributes('style')).not.toContain('--entity-hero-image')
    expect(wrapper.find('.marketplace-brand-statement').exists()).toBe(false)
  })

  it.each(Object.keys(heroFamilies) as (keyof typeof heroFamilies)[])(
    'removes %s detail artwork and branding while preserving identity and actions',
    (family) => {
      const wrapper = mount(MarketplacePageHeader, {
        props: {
          heroFamily: family,
          entityEmphasis: 'detail',
          heroSize: 'expanded',
          heroVariant: 'photographic',
          backgroundImage: '/decorative-photo.webp',
          title: 'Entity name',
          description: 'Useful entity description',
          showBrandStatement: true,
        },
        slots: {
          breadcrumbs: '<nav>Home / Entity</nav>',
          metadata: '<span>Owner and status</span>',
          brand: '<span class="decorative-slogan">Decorative slogan</span>',
          action: '<button>Edit entity</button>',
        },
      })
      expect(wrapper.attributes('data-hero-variant')).toBe('neutral')
      expect(wrapper.attributes('data-hero-artwork')).toBeUndefined()
      expect(wrapper.attributes('data-header-surface')).toBe('card')
      expect(wrapper.attributes('style')).not.toContain('image')
      expect(wrapper.classes()).not.toContain('domains-hero--with-brand')
      expect(wrapper.find('.decorative-slogan, .marketplace-brand-statement').exists()).toBe(false)
      expect(wrapper.get('h1').text()).toBe('Entity name')
      expect(wrapper.text()).toContain('Useful entity description')
      expect(wrapper.text()).toContain('Owner and status')
      expect(wrapper.get('nav').text()).toBe('Home / Entity')
      expect(wrapper.get('button').text()).toBe('Edit entity')
    },
  )

  it('maps business photography, operational graphics and neutral identity without entity logic', () => {
    // Each family gets a deliberate presentation rather than a title or route heuristic.
    for (const [family, config] of Object.entries(heroFamilies)) {
      const wrapper = mount(EntityHero, { props: { family: family as keyof typeof heroFamilies } })
      expect(wrapper.attributes('data-hero-variant')).toBe(config.variant)
      expect(wrapper.attributes('style') ?? '').toContain(config.image ? '--entity-hero-image' : '')
    }
  })

  it('keeps breadcrumbs, identity, status, metadata, actions and branding with their callers', () => {
    // A shared surface never removes entity information or invents business actions.
    const wrapper = mount(EntityHero, {
      props: { family: 'product', size: 'expanded' },
      slots: {
        breadcrumbs: '<nav>Home / Products</nav>',
        identity: '<h1>Customer</h1>',
        status: '<span>Published</span>',
        metadata: '<span>Owner</span>',
        brand: '<span>Existing slogan</span>',
        actions: '<button>Edit</button>',
      },
    })
    expect(wrapper.attributes('data-hero-size')).toBe('expanded')
    expect(wrapper.find('nav').text()).toBe('Home / Products')
    expect(wrapper.text()).toContain('Published')
    expect(wrapper.find('button').text()).toBe('Edit')
  })

  it('adapts the existing header without changing legacy workflow surfaces', () => {
    // Legacy compact workflows stay compact; adopted entities expose explicit hero geometry.
    const legacy = mount(MarketplacePageHeader, {
      props: { title: 'Workflow', showBrandStatement: false },
    })
    expect(legacy.find('.entity-hero').exists()).toBe(false)
    const adopted = mount(MarketplacePageHeader, {
      props: { heroFamily: 'glossary', title: 'Workforce', showBrandStatement: false },
    })
    expect(adopted.attributes('data-hero-variant')).toBe('graphical')
    expect(adopted.find('h1').text()).toBe('Workforce')
    expect(adopted.classes()).not.toContain('domains-hero--with-brand')

    const branded = mount(MarketplacePageHeader, {
      props: {
        heroFamily: 'glossary',
        variant: 'banner',
        title: 'Glossaries',
        showBrandStatement: true,
      },
    })
    expect(branded.classes()).toContain('domains-hero--with-brand')
  })
})
