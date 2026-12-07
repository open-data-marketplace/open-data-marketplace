import { setAnonymousVisitor } from '../../services/accessState'
import { shallowMount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import TechnicalMetadataAdmin from './TechnicalMetadataAdmin.vue'

describe('TechnicalMetadataAdmin', () => {
  it.each([
    'source-systems',
    'move-assets',
    'scan-queue',
    'metamodel-overview',
    'asset-types',
    'relationship-types',
    'attribute-definitions',
  ] as const)('uses the same full-width hero and integrated breadcrumb for %s', (activeTab) => {
    const wrapper = shallowMount(TechnicalMetadataAdmin, {
      global: {
        stubs: {
          MarketplacePageComposition: false,
          MarketplacePage: false,
          MarketplacePageContainer: false,
          EntityHero: false,
          MarketplacePageHeader: false,
          AppBreadcrumb: false,
        },
      },
      props: { activeTab, managedSources: true, canMoveAssets: true },
    })

    expect(wrapper.get('.marketplace-page-frame').attributes('data-page-frame')).toBe('')
    const hero = wrapper.get('.marketplace-page-frame > .entity-hero--bleed')
    expect(hero.attributes('data-hero-family')).toBe('source-system')
    expect(hero.get('h1').text()).toBe('Metadata Configuration')
    expect(hero.find('.domains-hero__eyebrow').exists()).toBe(false)
    expect(hero.text()).not.toContain('ADMINISTRATION')
    expect(wrapper.findComponent({ name: 'AppBreadcrumb' }).props('route')).toBe(
      `admin/technical-metadata/${activeTab}`,
    )
    expect(hero.find('.container.page-header--hero.page-header--browse').exists()).toBe(true)
    expect(hero.get('.app-breadcrumb--overlay').attributes('data-breadcrumb-placement')).toBe(
      'integrated',
    )
    expect(
      hero.get('.marketplace-page-header.entity-hero--embedded').attributes('data-header-variant'),
    ).toBe('banner')
    expect(wrapper.findAll('h1')).toHaveLength(1)
    expect(wrapper.get('.technical-metadata-admin__container').find('.entity-hero').exists()).toBe(
      false,
    )
  })

  it('keeps the same landing layout for application domain owners', () => {
    const wrapper = shallowMount(TechnicalMetadataAdmin, {
      global: {
        stubs: {
          MarketplacePageComposition: false,
          MarketplacePage: false,
          MarketplacePageContainer: false,
          MarketplacePageNavigation: false,
          EntityHero: false,
        },
      },
      props: { activeTab: 'source-systems', managedSources: true, sourceSystemsOnly: true },
    })
    expect(wrapper.find('.entity-hero--bleed').exists()).toBe(true)
    expect(wrapper.findAll('.technical-metadata-tabs a').map((link) => link.text())).toEqual([
      'Source Systems',
    ])
  })

  it('uses the existing detail route without duplicating the administration hero and tabs', () => {
    const wrapper = shallowMount(TechnicalMetadataAdmin, {
      // Render layout slots while keeping technical data components isolated.
      global: {
        stubs: {
          MarketplacePageComposition: false,
          MarketplacePage: false,
          MarketplacePageContainer: false,
          MarketplacePageNavigation: false,
        },
      },
      props: { activeTab: 'source-systems', sourceSystemId: 5, sourceDetailTab: 'columns' },
    })
    expect(wrapper.findComponent({ name: 'SourceSystemDetail' }).attributes()).toMatchObject({
      'system-id': '5',
      'active-tab': 'columns',
    })
    expect(wrapper.find('.technical-metadata-tabs').exists()).toBe(false)
    expect(wrapper.findComponent({ name: 'MarketplacePageHeader' }).exists()).toBe(false)
    expect(wrapper.findComponent({ name: 'EntityHero' }).exists()).toBe(false)
  })
  it('keeps the administration sections in order and marks the current route', () => {
    const wrapper = shallowMount(TechnicalMetadataAdmin, {
      // Render layout slots while keeping technical data components isolated.
      global: {
        stubs: {
          MarketplacePageComposition: false,
          MarketplacePage: false,
          MarketplacePageContainer: false,
          MarketplacePageNavigation: false,
        },
      },
      props: { activeTab: 'relationship-types', managedSources: true, canMoveAssets: true },
    })

    expect(wrapper.findAll('.technical-metadata-tabs a').map((link) => link.text())).toEqual([
      'Source Systems',
      'Move assets',
      'Scan queue',
      'Metamodel Overview',
      'Asset Types',
      'Relationship Types',
      'Attribute Definitions',
    ])
    expect(wrapper.get('.technical-metadata-tabs a[aria-current="page"]').text()).toBe(
      'Relationship Types',
    )
    expect(
      wrapper.find('.marketplace-page-frame__content > .technical-metadata-tabs').exists(),
    ).toBe(true)
    expect(wrapper.find('.technical-metadata-panel .technical-metadata-tabs').exists()).toBe(false)
    expect(wrapper.get('.technical-metadata-tabs').classes()).not.toContain(
      'marketplace-page-navigation--wrap',
    )
    expect(wrapper.findComponent({ name: 'RelationshipTypesAdminPage' }).exists()).toBe(true)
    expect(wrapper.get('.marketplace-page-frame').attributes('data-page-frame')).toBe('')
    expect(wrapper.findComponent({ name: 'EntityHero' }).exists()).toBe(true)
  })

  it('navigates between the tab routes', async () => {
    const wrapper = shallowMount(TechnicalMetadataAdmin, {
      // Render layout slots while keeping technical data components isolated.
      global: {
        stubs: {
          MarketplacePageComposition: false,
          MarketplacePage: false,
          MarketplacePageContainer: false,
          MarketplacePageNavigation: false,
        },
      },
      props: { activeTab: 'source-systems', managedSources: true, canMoveAssets: true },
    })

    await wrapper.get('a[href="#admin/technical-metadata/attribute-definitions"]').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([
      ['admin/technical-metadata/attribute-definitions'],
    ])
    expect(wrapper.findComponent({ name: 'SourceSystemsOverview' }).exists()).toBe(true)
    expect(wrapper.findComponent({ name: 'AssetTypesAdminPage' }).exists()).toBe(false)
  })

  it('mounts Attribute Definitions within the unchanged shell', () => {
    const wrapper = shallowMount(TechnicalMetadataAdmin, {
      // Render layout slots while keeping technical data components isolated.
      global: {
        stubs: {
          MarketplacePageComposition: false,
          MarketplacePage: false,
          MarketplacePageContainer: false,
          MarketplacePageNavigation: false,
        },
      },
      props: { activeTab: 'attribute-definitions', managedSources: true },
    })
    expect(wrapper.get('.technical-metadata-tabs a[aria-current="page"]').text()).toBe(
      'Attribute Definitions',
    )
    expect(wrapper.findComponent({ name: 'AttributeDefinitionsAdminPage' }).exists()).toBe(true)
    expect(wrapper.findComponent({ name: 'RelationshipTypesAdminPage' }).exists()).toBe(false)
  })

  it('keeps the landing hero and overlay breadcrumb on the source creation route', async () => {
    const wrapper = shallowMount(TechnicalMetadataAdmin, {
      // Render layout slots while keeping technical data components isolated.
      global: {
        stubs: {
          MarketplacePageComposition: false,
          MarketplacePage: false,
          MarketplacePageContainer: false,
          MarketplacePageNavigation: false,
          EntityHero: false,
          MarketplacePageHeader: false,
          AppBreadcrumb: false,
        },
      },
      props: { activeTab: 'source-systems', managedSources: true, canMoveAssets: true },
    })
    await wrapper.setProps({ creatingSource: true })
    const hero = wrapper.get('.entity-hero--bleed')
    expect(hero.attributes('data-hero-family')).toBe('source-system')
    expect(hero.get('.app-breadcrumb--overlay').text()).toContain('New source system')
    expect(hero.get('a[href="#admin/technical-metadata/source-systems"]').text()).toBe(
      'Source systems',
    )
    expect(wrapper.get('#technical-metadata-title').text()).toBe('Add new source system')
    expect(wrapper.find('.technical-metadata-tabs').exists()).toBe(false)
    expect(wrapper.findAll('h1')).toHaveLength(1)
    expect(wrapper.findComponent({ name: 'SourceSystemsOverview' }).attributes('creating')).toBe(
      'true',
    )
    await wrapper.setProps({ creatingSource: false })
    expect(wrapper.find('.entity-hero--bleed').exists()).toBe(true)
    expect(wrapper.get('#technical-metadata-title').text()).toBe('Metadata Configuration')
    expect(wrapper.findAll('.technical-metadata-tabs a')).toHaveLength(7)
    expect(wrapper.get('.app-breadcrumb [aria-current="page"]').text()).toBe('Source systems')
  })
})

it('hides all administration tabs from anonymous source catalogue readers', () => {
  // The existing URL serves catalogue browsing while metamodel and queue pages stay protected.
  setAnonymousVisitor(true)
  const wrapper = shallowMount(TechnicalMetadataAdmin, {
    props: { activeTab: 'source-systems', managedSources: false },
    global: {
      stubs: {
        MarketplacePage: false,
        MarketplacePageContainer: false,
        MarketplacePageNavigation: false,
      },
    },
  })
  try {
    expect(wrapper.find('.technical-metadata-tabs').exists()).toBe(false)
    expect(
      wrapper.findComponent({ name: 'SourceSystemsOverview' }).attributes('managed-sources'),
    ).toBe('false')
  } finally {
    wrapper.unmount()
    setAnonymousVisitor(false)
  }
})

it.each([
  { grant: undefined, sourceSystemsOnly: false, anonymous: false, allowed: false },
  { grant: false, sourceSystemsOnly: false, anonymous: false, allowed: false },
  { grant: true, sourceSystemsOnly: false, anonymous: false, allowed: true },
  { grant: true, sourceSystemsOnly: true, anonymous: false, allowed: false },
  { grant: true, sourceSystemsOnly: false, anonymous: true, allowed: false },
])('requires an administrator grant for the move tab and workflow: %o', (scenario) => {
  // Hiding navigation must also prevent the privileged workflow from mounting via its active tab.
  setAnonymousVisitor(scenario.anonymous)
  const wrapper = shallowMount(TechnicalMetadataAdmin, {
    props: {
      activeTab: 'move-assets',
      managedSources: !scenario.anonymous,
      canMoveAssets: scenario.grant,
      sourceSystemsOnly: scenario.sourceSystemsOnly,
    },
    global: {
      stubs: {
        MarketplacePage: false,
        MarketplacePageContainer: false,
        MarketplacePageNavigation: false,
      },
    },
  })
  try {
    expect(wrapper.find('a[href="#admin/technical-metadata/move-assets"]').exists()).toBe(
      scenario.allowed,
    )
    expect(wrapper.findComponent({ name: 'SourceAssetMoves' }).exists()).toBe(scenario.allowed)
    if (!scenario.allowed)
      expect(wrapper.get('[role="alert"]').text()).toContain('Only signed-in administrators')
  } finally {
    wrapper.unmount()
    setAnonymousVisitor(false)
  }
})
