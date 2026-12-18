import * as classifications from '../../services/classifications'
// jsdom does not expose the browser worker used for Explorer graph layout.
vi.mock('elkjs/lib/elk-api.js', () => ({
  default: class {
    layout = vi.fn(async (graph: unknown) => graph)
    terminateWorker = vi.fn()
  },
}))
vi.mock('../../services/classifications', async (original) => ({
  ...(await original<typeof import('../../services/classifications')>()),
  // Page fixtures return server decisions; components never synthesize inherited levels.
  getEffectiveClassifications: vi.fn(
    async (targets: import('../../services/classifications').TargetReference[]) =>
      targets.map((target) => ({
        ...target,
        direct_classification: null,
        direct_assignment_id: null,
        effective_classification: { code: 'UNCLASSIFIED', rank: null },
        is_inherited: false,
        inherited_from: [],
      })),
  ),
  getPropagationSummary: vi.fn(
    async (target: import('../../services/classifications').TargetReference) => ({
      ...target,
      classification: { code: 'UNCLASSIFIED', rank: null },
      total: 0,
      counts_by_type: {},
    }),
  ),
}))
import { directoryResponse } from '../../testUtils'
import * as qualityApi from '../../services/dataQuality'
import { scoreDetails } from '../data_quality/scorePopoverFixtures'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setFavoritesAccount } from '../../services/dataProductActions'
import { onSignInRequested, setAnonymousVisitor } from '../../services/accessState'
import DataProductConsumerDetail from './DataProductConsumerDetail.vue'
import { compatibilityFixture } from './compatibilityFixtures'
import { publicationProduct, publicationDetails } from './publicationFixtures'

const product = {
  id: 30,
  name: 'Customer Insights',
  definition: 'A real customer definition from the API.',
  type: 'subject-oriented' as const,
  update_frequency: 'daily' as const,
  data_product_owner_id: 1,
  domain_id: 10,
  certification_status: false,
  status: 'published',
  icon: 'analytics',
  last_updated: '2026-10-01T00:00:00Z',
}
const domain = {
  id: 10,
  name: 'Customer',
  description: 'Customer data',
  functional_owner_id: 2,
  icon: 'users',
}
const users = [
  {
    id: 1,
    username: 'product-owner',
    firstname: 'Product',
    lastname: 'Owner',
    email: 'product@example.com',
    roles_and_responsibilities: [],
    role: 'guest',
  },
  {
    id: 2,
    username: 'domain-owner',
    firstname: 'Domain',
    lastname: 'Owner',
    email: 'domain@example.com',
    role: 'guest',
    roles_and_responsibilities: [
      {
        id: 1,
        role: 'data_domain_owner',
        role_label: 'Data Domain Owner',
        description: 'Accountable for governance, quality and value in the domain.',
        domain: { id: 10, name: 'Customer' },
      },
    ],
  },
]
const assetLink = {
  id: 12,
  asset: {
    id: 5,
    asset_type_id: 4,
    name: 'dim_customer',
    display_name: 'Customer master data',
    description: 'Customer records',
    status: 'active',
    origin: 'discovered',
    source_system_id: 3,
    external_id: 'customer-table',
    external_qualified_name: 'customer.dim_customer',
    external_url: null,
    metadata_json: null,
    created_at: '2026-10-15T12:00:00',
    updated_at: '2026-10-15T12:00:00',
    first_discovered_at: null,
    last_seen_at: null,
    metadata_updated_at: null,
  },
  asset_type_name: 'Table',
  source_system_name: 'Customer DB',
}

function qualityResponse(assets: Array<typeof assetLink>, validAssets: number) {
  const scores = ['96', '84', '73']
  const rows = assets.map((link, index) => {
    const isValid = index < validAssets
    const score = isValid ? (scores[index % scores.length] ?? '96') : null
    const ragStatus =
      score === null ? 'unknown' : score === '96' ? 'green' : score === '84' ? 'amber' : 'red'
    return {
      asset: {
        id: link.asset.id,
        name: link.asset.display_name || link.asset.name,
        asset_type_id: link.asset.asset_type_id,
        asset_type_name: link.asset_type_name,
        source_system_id: link.asset.source_system_id,
        source_system_name: link.source_system_name,
        data_domain_id: null,
        data_domain_name: null,
      },
      score,
      rag_status: ragStatus,
      coverage: isValid ? '100.00' : '0.00',
      critical_failure: false,
      total_checks: 2,
      passed_checks: isValid ? 2 : 0,
      warned_checks: 0,
      failed_checks: 0,
      error_checks: 0,
      missing_checks: isValid ? 0 : 2,
      assessed_at: '2026-10-27T12:00:00',
      latest_execution_at: '2026-10-27T11:00:00',
    }
  })
  const validScores = rows.slice(0, validAssets).map((row) => Number(row.score))
  const score =
    validScores.length > 0
      ? (validScores.reduce((total, value) => total + value, 0) / validScores.length).toFixed(2)
      : null
  const coverage = assets.length > 0 ? ((validAssets / assets.length) * 100).toFixed(2) : '0.00'
  const ragStatus =
    score === null || Number(coverage) < 80
      ? 'unknown'
      : Number(score) < 80
        ? 'red'
        : Number(score) < 95
          ? 'amber'
          : 'green'
  return {
    product_id: 30,
    score,
    rag_status: ragStatus,
    coverage,
    asset_coverage: coverage,
    total_assets: assets.length,
    assets_with_valid_assessments: validAssets,
    assets_without_assessments: 0,
    assets_with_unknown_assessments: assets.length - validAssets,
    total_checks: assets.length * 2,
    passed_checks: validAssets * 2,
    warned_checks: 0,
    failed_checks: 0,
    error_checks: 0,
    missing_checks: (assets.length - validAssets) * 2,
    assessed_at: assets.length > 0 ? '2026-10-27T12:00:00' : null,
    assets: rows,
    contributing_assets: rows.slice(0, validAssets),
    unknown_assets: rows.slice(validAssets).map((row) => row.asset),
  }
}

function setupFetch(
  certificationStatus = false,
  assets = [assetLink],
  validAssets = assets.length,
  qualityFailures = 0,
  overrides: Record<string, unknown> = {},
) {
  let qualityCalls = 0
  const responses: Record<string, unknown> = {
    '/api/me/favorites/data-products': [],
    '/api/data-products/30': { ...product, certification_status: certificationStatus },
    '/api/domains/10': domain,
    '/api/data-products/30/publication-detail': {
      data_product_id: 30,
      family_id: 1,
      family_public_id: '00000000-0000-4000-8000-000000000001',
      major_version: 1,
      environment: 'production',
      predecessor_id: null,
      publication_method: 'steward_ui',
      creation_method_known: false,
      creation_actor: null,
      current_release: null,
      siblings: [
        {
          id: 30,
          major_version: 1,
          environment: 'production',
          status: 'published',
          current_published_version: '1.0.0',
          predecessor_id: null,
          is_viewing: true,
          is_latest_major: true,
        },
      ],
      next_major: {
        version: '2.0.0',
        family_id: 1,
        predecessor_id: 30,
        available: false,
        reason: 'Publish the initial major first.',
      },
      permissions: {
        can_manage: false,
        can_publish: false,
        can_create_major: false,
        managed_version: false,
      },
    },
    '/api/data-products/30/release-summaries': { items: [], total: 0, offset: 0, limit: 20 },
    '/api/data-products/30/assets': { items: assets, total: assets.length },
    '/api/data-use-contracts': { items: [], total: 0, page: 1, page_size: 5, total_pages: 0 },
    ...overrides,
  }
  const fetch = vi.fn((input: RequestInfo | URL) => {
    if (String(input).includes('/me/favorites/data-products/'))
      return Promise.resolve(new Response(null, { status: 204 }))
    const directory = directoryResponse(input, users)
    if (directory) return Promise.resolve(directory)
    // Anonymous catalogue reads use public routes while sharing these presentation fixtures.
    const url = new URL(String(input), 'http://localhost')
    const path = url.pathname.replace('/api/public/', '/api/')
    if (path === '/api/data-quality/products/30/assessment') {
      qualityCalls += 1
      if (qualityCalls <= qualityFailures)
        return Promise.resolve(
          new Response(JSON.stringify({ detail: 'Unavailable' }), {
            status: 503,
            headers: { 'Content-Type': 'application/json' },
          }),
        )
      return Promise.resolve(
        new Response(JSON.stringify(qualityResponse(assets, validAssets)), {
          headers: { 'Content-Type': 'application/json' },
        }),
      )
    }
    return Promise.resolve(
      new Response(
        JSON.stringify(
          path === '/api/data-products/30/assets'
            ? {
                items: assets.slice(
                  Number(url.searchParams.get('offset') ?? 0),
                  Number(url.searchParams.get('offset') ?? 0) +
                    Number(url.searchParams.get('limit') ?? 100),
                ),
                total: assets.length,
              }
            : responses[path],
        ),
        {
          headers: { 'Content-Type': 'application/json' },
        },
      ),
    )
  })
  vi.stubGlobal('fetch', fetch)
  return fetch
}

beforeEach(() => {
  window.history.replaceState(null, '', '/#products/30')
  setFavoritesAccount(null)
  setFavoritesAccount(1)
})

afterEach(() => {
  setAnonymousVisitor(false)
  vi.unstubAllGlobals()
  localStorage.clear()
})

describe('DataProductConsumerDetail', () => {
  it('removes compatibility emphasis when the current assessment has recovered', async () => {
    // A scan after the Product read can already have verified the same baseline's recovery.
    const { assessment } = compatibilityFixture()
    const fetch = setupFetch(false, [assetLink], 1, 0, {
      '/api/data-products/30': {
        ...product,
        current_published_version: '1.0.0',
        compatibility_status: 'broken',
      },
      '/api/data-products/30/compatibility': { ...assessment, status: 'compatible', sources: [] },
    })
    const wrapper = mount(DataProductConsumerDetail, { props: { productId: 30 } })
    await flushPromises()
    expect(wrapper.find('.product-compatibility-badge').exists()).toBe(false)
    expect(wrapper.find('.product-compatibility-alert').exists()).toBe(false)
    expect(fetch.mock.calls.some(([input]) => String(input).includes('/releases/1.0.0'))).toBe(
      false,
    )
    wrapper.unmount()
  })

  it('ignores late findings after navigating to a different Product', async () => {
    // Findings for the previous Product never color a new Product's Assets or header.
    const { assessment, snapshot } = compatibilityFixture()
    const fetch = setupFetch(false, [assetLink], 1, 0, {
      '/api/data-products/30': {
        ...product,
        current_published_version: '1.0.0',
        compatibility_status: 'broken',
      },
      '/api/data-products/31': {
        ...product,
        id: 31,
        name: 'Recovered product',
        current_published_version: '1.1.0',
        compatibility_status: 'compatible',
      },
      '/api/data-products/31/assets': { items: [], total: 0 },
      '/api/data-products/30/releases/1.0.0': { schema_snapshot: snapshot },
    })
    const respond = fetch.getMockImplementation()!
    let finish: (response: Response) => void = () => {
      throw new Error('Compatibility request was not made')
    }
    fetch.mockImplementation((input) =>
      String(input).endsWith('/compatibility')
        ? new Promise<Response>((resolve) => {
            finish = resolve
          })
        : respond(input),
    )
    const wrapper = mount(DataProductConsumerDetail, { props: { productId: 30 } })
    await flushPromises()
    await wrapper.setProps({ productId: 31 })
    await flushPromises()
    finish(Response.json(assessment))
    await flushPromises()
    expect(wrapper.find('h1').text()).toBe('Recovered product')
    expect(wrapper.find('.product-compatibility-badge').exists()).toBe(false)
    expect(wrapper.findAll('.product-compatibility-row')).toHaveLength(0)
    wrapper.unmount()
  })
  it('highlights affected tables and explains a removed column through focus and click', async () => {
    // The table row represents the implicit column promise while quality remains independent.
    const { assessment, snapshot } = compatibilityFixture()
    const address = {
      ...assetLink,
      asset: { ...assetLink.asset, name: 'customer_address', display_name: 'Customer address' },
    }
    const profile = {
      ...assetLink,
      id: 13,
      asset: {
        ...assetLink.asset,
        id: 7,
        name: 'customer_master',
        display_name: 'Customer profile',
      },
    }
    setupFetch(false, [address, profile], 2, 0, {
      '/api/data-products/30': {
        ...product,
        current_published_version: '1.0.0',
        compatibility_status: 'broken',
      },
      '/api/data-products/30/compatibility': assessment,
      '/api/data-products/30/releases/1.0.0': { schema_snapshot: snapshot },
    })
    const wrapper = mount(DataProductConsumerDetail, {
      props: { productId: 30 },
      attachTo: document.body,
    })
    try {
      await flushPromises()
      await wrapper.get('#product-tab-data-assets').trigger('click')
      expect(wrapper.findAll('.product-compatibility-row')).toHaveLength(2)
      expect(wrapper.find('.product-compatibility-alert').text()).toContain(
        '2 assets break the published schema',
      )
      expect(wrapper.text()).toContain('Missing column: postcode')
      expect(wrapper.text()).toContain('Table renamed: customer_profile → customer_master')
      expect(wrapper.find('.data-assets-table__quality--green').text()).toBe('96%')
      const trigger = wrapper.get<HTMLButtonElement>(
        'button[aria-label="Explain schema issues for customer_address"]',
      )
      trigger.element.focus()
      await flushPromises()
      expect(document.querySelector('[role="dialog"]')?.textContent).toContain(
        'VARCHAR(10), nullable',
      )
      expect(document.querySelector('[role="dialog"]')?.textContent).toContain(
        'Published baseline: v1.0.0',
      )
      await trigger.trigger('click')
      await flushPromises()
      document.querySelector<HTMLButtonElement>('[aria-label="Close schema issues"]')!.click()
      await flushPromises()
      expect(document.querySelector('.product-compatibility-popover')).toBeNull()
      expect(document.activeElement).toBe(trigger.element)
    } finally {
      wrapper.unmount()
    }
  })

  it('retains the broken badge when details fail and offers an honest reload', async () => {
    // A transport failure cannot look like zero affected Assets or verified recovery.
    setupFetch(false, [assetLink], 1, 0, {
      '/api/data-products/30': {
        ...product,
        current_published_version: '1.0.0',
        compatibility_status: 'broken',
      },
      '/api/data-products/30/compatibility': null,
    })
    const wrapper = mount(DataProductConsumerDetail, { props: { productId: 30 } })
    await flushPromises()
    expect(wrapper.find('.product-compatibility-badge').text()).toBe('Broken compatibility')
    expect(wrapper.find('.product-compatibility-alert').text()).toContain(
      'Compatibility details could not be loaded',
    )
    expect(wrapper.find('.product-compatibility-alert button').text()).toBe('Reload product')
    expect(wrapper.findAll('.product-compatibility-row')).toHaveLength(0)
    wrapper.unmount()
  })
  it('offers one contextual publication sign-in action without treating anonymous access as an error', async () => {
    // Public metadata remains readable while private publication evidence has one authentication action.
    const fetch = setupFetch()
    setAnonymousVisitor(true)
    const signIn = vi.fn()
    const stop = onSignInRequested(signIn)
    const wrapper = mount(DataProductConsumerDetail, { props: { productId: 30 } })
    try {
      await flushPromises()
      const guidance = wrapper.get('.publication-signin-note')
      expect(
        wrapper.text().match(/to view publication details and immutable declarations\./g),
      ).toHaveLength(1)
      expect(guidance.attributes('role')).toBeUndefined()
      expect(guidance.find('[role="alert"]').exists()).toBe(false)
      expect(wrapper.find('.data-assets-note[role="alert"]').exists()).toBe(false)
      expect(wrapper.find('.data-product-introduction__definition').text()).toBe(product.definition)
      expect(wrapper.find('.data-product-publication-badges').exists()).toBe(true)
      expect(fetch.mock.calls.some(([url]) => String(url).includes('/publication-detail'))).toBe(
        false,
      )
      await guidance.get('button').trigger('click')
      expect(signIn).toHaveBeenCalledExactlyOnceWith('products/30')
    } finally {
      wrapper.unmount()
      stop()
    }
  })
  it('opens linked contracts on demand and includes the tab in keyboard navigation', async () => {
    const fetch = setupFetch()
    const wrapper = mount(DataProductConsumerDetail, {
      props: { productId: 30 },
      attachTo: document.body,
      global: { stubs: { DataExplorer: true } },
    })
    try {
      await flushPromises()
      expect(fetch.mock.calls.some(([url]) => String(url).includes('/data-use-contracts'))).toBe(
        false,
      )
      await wrapper.get('#product-tab-data-use-contracts').trigger('click')
      await flushPromises()
      expect(wrapper.get('#product-tab-data-use-contracts').attributes('aria-selected')).toBe(
        'true',
      )
      expect(wrapper.get('#product-panel-data-use-contracts').text()).toContain(
        'No data use contracts yet',
      )
      const call = fetch.mock.calls.find(([url]) => String(url).includes('/data-use-contracts'))
      expect(
        new URL(String(call?.[0]), 'http://localhost').searchParams.get('data_product_id'),
      ).toBe('30')
      await wrapper.get('#product-tab-data-use-contracts').trigger('keydown', { key: 'ArrowRight' })
      expect(wrapper.get('#product-tab-explorer').attributes('aria-selected')).toBe('true')
      await wrapper.get('#product-tab-explorer').trigger('keydown', { key: 'ArrowRight' })
      expect(wrapper.get('#product-tab-releases').attributes('aria-selected')).toBe('true')
      await wrapper.get('#product-tab-releases').trigger('keydown', { key: 'ArrowRight' })
      expect(wrapper.get('#product-tab-overview').attributes('aria-selected')).toBe('true')
      await wrapper.get('#product-tab-overview').trigger('keydown', { key: 'ArrowLeft' })
      expect(wrapper.get('#product-tab-releases').attributes('aria-selected')).toBe('true')
      await wrapper.get('#product-tab-releases').trigger('keydown', { key: 'ArrowLeft' })
      expect(wrapper.get('#product-tab-explorer').attributes('aria-selected')).toBe('true')
      await wrapper.get('#product-tab-explorer').trigger('keydown', { key: 'ArrowLeft' })
      expect(wrapper.get('#product-tab-data-use-contracts').attributes('aria-selected')).toBe(
        'true',
      )
      expect(document.activeElement?.id).toBe('product-tab-data-use-contracts')
      await flushPromises()
    } finally {
      wrapper.unmount()
    }
  })
  it('renders API-backed product details, relationships, owners, and uncertified status', async () => {
    setupFetch()
    const wrapper = mount(DataProductConsumerDetail, { props: { productId: 30 } })
    expect(wrapper.get('[role="status"]').attributes('aria-label')).toBe('Loading data product')
    await flushPromises()

    expect(wrapper.findAll('h1')).toHaveLength(1)
    expect(wrapper.get('h1').text()).toBe(product.name)
    // Trust and version choices sit below the title; the full narrative has its own overview card.
    const hero = wrapper.get('.entity-hero--bleed')
    expect(hero.attributes('data-entity-emphasis')).toBe('detail')
    expect(hero.attributes('data-hero-size')).toBe('compact')
    expect(hero.find('.app-breadcrumb--overlay').exists()).toBe(true)
    expect(hero.find('.data-product-publication-badges').exists()).toBe(true)
    expect(hero.find('.data-product-hero__definition').exists()).toBe(false)
    const summary = hero.get('.data-product-summary')
    expect(hero.get('h1').element.nextElementSibling).toBe(summary.element)
    expect(summary.find('.data-product-publication-badges').exists()).toBe(true)
    expect(summary.find('.page-header__description').exists()).toBe(false)
    // Version choices belong with publication status and retain their current-page cue.
    const majorNavigation = summary.get('nav[aria-label="Major versions"]')
    expect(majorNavigation.get('a[aria-current="page"]').attributes('href')).toBe('#products/30')
    expect(wrapper.classes()).not.toContain('container')
    // The overview keeps a single definition so readers do not see duplicate copy.
    const description = wrapper.get('.description-product-card')
    expect(wrapper.get('.about-product-card').element.nextElementSibling).toBe(description.element)
    expect(description.get('.data-product-introduction__definition').text()).toBe(
      product.definition,
    )
    expect(wrapper.get('.about-product-card').text()).not.toContain(product.definition)
    expect(
      wrapper.findAll('p').filter((paragraph) => paragraph.text() === product.definition),
    ).toHaveLength(1)
    expect(wrapper.get('.certification-badge').text()).toContain('Not certified')
    expect(wrapper.get('.governance-card').text()).toContain('Published')
    expect(wrapper.find('.entity-icon-badge').exists()).toBe(true)
    // Each description group directly pairs one named term with its value.
    const pairs = wrapper.get('dl.data-product-metadata').element.children
    expect(
      Array.from(pairs, (group) => Array.from(group.children, (node) => node.tagName)),
    ).toEqual(Array(4).fill(['DT', 'DD']))
    expect(Array.from(pairs, (group) => group.querySelector('dt')?.textContent?.trim())).toEqual([
      'Domain',
      'Data product type',
      'Update frequency',
      'Last updated',
    ])
    expect(wrapper.get('.data-product-metadata').text()).toContain('subject-oriented')
    expect(wrapper.get('.data-product-metadata').text()).toContain('daily')
    expect(wrapper.get('.data-product-metadata').text()).toContain('2026')
    expect(wrapper.get('a[href="#domains/10"]').text()).toBe('Customer')
    expect(wrapper.get('.ownership-card').text()).toContain('Product Owner')
    expect(wrapper.get('.ownership-card').text()).toContain('Domain Owner')
    expect(wrapper.text()).not.toContain('product@example.com')
    expect(wrapper.get('.data-quality-card').text()).toContain('Healthy')
    expect(wrapper.text()).not.toContain('Version 2.1')

    const overviewAssets = wrapper
      .findAll('.data-assets-table__name strong')
      .map((cell) => cell.text())
    await wrapper.get('#product-tab-data-assets').trigger('click')
    expect(wrapper.get('#product-panel-data-assets .data-assets-table').classes()).not.toContain(
      'data-assets-table--preview',
    )
    expect(wrapper.get('#product-panel-data-assets').text()).toContain('Data assets')
    expect(wrapper.findAll('.data-assets-table__name strong').map((cell) => cell.text())).toEqual(
      overviewAssets,
    )
    expect(overviewAssets).toEqual(['Customer master data'])
  })

  it('keeps published version controls in the hero without a duplicate release strip', async () => {
    setupFetch(false, [assetLink], 1, 0, {
      '/api/data-products/30': publicationProduct,
      '/api/data-products/30/publication-detail': {
        ...publicationDetails,
        siblings: [
          {
            id: 30,
            major_version: 1,
            environment: 'production',
            status: 'published',
            current_published_version: '1.1.0',
            predecessor_id: null,
            is_viewing: true,
            is_latest_major: true,
          },
        ],
      },
    })
    const wrapper = mount(DataProductConsumerDetail, { props: { productId: 30 } })
    try {
      await flushPromises()
      const summary = wrapper.get('.data-product-hero .data-product-summary')
      expect(summary.text()).toContain('v1.1.0')
      expect(summary.get('.product-channel-badge').text()).toBe('API')
      expect(summary.get('a[aria-current="page"]').attributes('href')).toBe('#products/30')
      expect(wrapper.find('.product-release-strip').exists()).toBe(false)
      expect(wrapper.get('.view-product-contract').attributes('disabled')).toBeUndefined()
      expect(wrapper.find('.publication-card').exists()).toBe(false)
      expect(wrapper.text()).not.toContain('No managed release has been published.')
    } finally {
      wrapper.unmount()
    }
  })

  it('shows every linked asset in the overview with its details link', async () => {
    const assets = Array.from({ length: 4 }, (_, index) => ({
      ...assetLink,
      id: assetLink.id + index,
      asset: {
        ...assetLink.asset,
        id: assetLink.asset.id + index,
        name: `customer_table_${index + 1}`,
        display_name: `Customer table ${index + 1}`,
      },
    }))
    setupFetch(false, assets)
    const wrapper = mount(DataProductConsumerDetail, { props: { productId: 30 } })
    await flushPromises()

    const preview = wrapper.get('.data-assets-card')
    expect(preview.get('h2').text()).toBe('Data assets')
    expect(preview.text()).toContain('4 linked assets')
    expect(preview.findAll('.data-assets-table tbody tr')).toHaveLength(4)
    expect(preview.findAll('.data-assets-table__name strong').map((cell) => cell.text())).toEqual([
      'Customer table 1',
      'Customer table 2',
      'Customer table 3',
      'Customer table 4',
    ])
    expect(preview.get('a[href="#assets/8"]').text()).toBe('Customer table 4')
    expect(preview.text()).toContain('Last updated')
    expect(preview.get('.data-assets-table').text()).toContain('Quality')
    expect(preview.get('.data-assets-table').classes()).toContain('data-assets-table--preview')

    await preview.get('.data-product-link').trigger('click')
    expect(wrapper.findAll('#product-panel-data-assets .data-assets-table tbody tr')).toHaveLength(
      4,
    )
    expect(wrapper.get('#product-panel-data-assets').text()).toContain(
      '4 linked to this data product',
    )
  })

  it('loads every membership page before displaying the complete overview inventory', async () => {
    const assets = Array.from({ length: 101 }, (_, index) => ({
      ...assetLink,
      id: assetLink.id + index,
      asset: { ...assetLink.asset, id: assetLink.asset.id + index },
    }))
    const fetch = setupFetch(false, assets)
    const wrapper = mount(DataProductConsumerDetail, { props: { productId: 30 } })
    try {
      await flushPromises()
      const inventory = wrapper.get('.data-assets-card')
      expect(inventory.findAll('tbody tr')).toHaveLength(101)
      expect(inventory.text()).toContain('101 linked assets')
      expect(inventory.get('a[href="#assets/105"]').text()).toBe('Customer master data')
      const requests = fetch.mock.calls
        .map(([input]) => new URL(String(input), 'http://localhost'))
        .filter((url) => url.pathname === '/api/data-products/30/assets')
      expect(requests.map((url) => url.searchParams.get('offset'))).toEqual(['0', '100'])
    } finally {
      wrapper.unmount()
    }
  })

  it.each(['empty', 'failed'])(
    'does not present a partial inventory after an %s later page',
    async (failure) => {
      const assets = Array.from({ length: 101 }, (_, index) => ({
        ...assetLink,
        id: assetLink.id + index,
        asset: { ...assetLink.asset, id: assetLink.asset.id + index },
      }))
      const fetch = setupFetch(false, assets)
      vi.stubGlobal('fetch', (input: RequestInfo | URL) => {
        const url = new URL(String(input), 'http://localhost')
        return url.pathname === '/api/data-products/30/assets' &&
          url.searchParams.get('offset') === '100'
          ? Promise.resolve(
              new Response(JSON.stringify({ items: [], total: 101 }), {
                status: failure === 'failed' ? 503 : 200,
                headers: { 'Content-Type': 'application/json' },
              }),
            )
          : fetch(input)
      })
      const wrapper = mount(DataProductConsumerDetail, { props: { productId: 30 } })
      try {
        await flushPromises()
        expect(wrapper.get('.data-assets-card [role="alert"]').text()).toContain(
          'Linked data assets could not be loaded.',
        )
        expect(wrapper.find('.data-assets-card table').exists()).toBe(false)
      } finally {
        wrapper.unmount()
      }
    },
  )

  it('opens selected-Asset evidence from both tables while preserving the Product summary dialog', async () => {
    const detailsSpy = vi
      .spyOn(qualityApi, 'getDataQualityScoreDetails')
      .mockResolvedValue(scoreDetails())
    const assets = ['Customer one', 'Customer two', 'Customer three'].map((name, index) => ({
      ...assetLink,
      id: assetLink.id + index,
      asset: {
        ...assetLink.asset,
        id: assetLink.asset.id + index,
        display_name: name,
      },
    }))
    const fetch = setupFetch(false, assets)
    const wrapper = mount(DataProductConsumerDetail, { props: { productId: 30 } })
    await flushPromises()

    expect(wrapper.get('.data-quality-card').text()).toContain('84.33%')
    expect(wrapper.find('.data-quality-card__footnote').exists()).toBe(false)
    expect(wrapper.findAll('.data-assets-table__quality').map((item) => item.text())).toEqual([
      '96%',
      '84%',
      '73%',
    ])
    expect(
      wrapper.findAll('.data-assets-table__quality').map((item) => item.element.tagName),
    ).toEqual(['BUTTON', 'BUTTON', 'BUTTON'])
    expect(
      fetch.mock.calls.filter(([url]) => String(url).includes('/data-quality/products/')),
    ).toHaveLength(1)

    await wrapper.findAll('.data-assets-table__quality')[1].trigger('click')
    await flushPromises()
    expect(detailsSpy).toHaveBeenLastCalledWith(6, 0)
    expect(wrapper.get('.asset-quality-modal h2').text()).toBe('Customer two')
    expect(wrapper.get('.asset-quality-modal a').attributes('href')).toBe(
      '#assets/6?tab=data-quality',
    )
    expect(wrapper.get('.data-quality-details').attributes('open')).toBeUndefined()
    await wrapper.get('.asset-quality-modal .tag-icon-button').trigger('click')
    await flushPromises()
    await wrapper.get('#product-tab-data-assets').trigger('click')
    await wrapper.findAll('.data-assets-table__quality')[2].trigger('click')
    await flushPromises()
    expect(detailsSpy).toHaveBeenLastCalledWith(7, 0)
    expect(wrapper.get('.asset-quality-modal h2').text()).toBe('Customer three')
    await wrapper.get('.asset-quality-modal .tag-icon-button').trigger('click')
    await flushPromises()
    await wrapper.get('#product-tab-overview').trigger('click')
    await wrapper.get('.data-quality-card__link').trigger('click')
    expect(wrapper.get('.data-quality-details a').attributes('href')).toBe(
      '#assets/5?tab=data-quality',
    )
    wrapper.unmount()
    detailsSpy.mockRestore()
  })

  it('shows partial and unknown assessments without substituting a zero score', async () => {
    const assets = [0, 1, 2].map((index) => ({
      ...assetLink,
      id: assetLink.id + index,
      asset: { ...assetLink.asset, id: assetLink.asset.id + index },
    }))
    setupFetch(false, assets, 1)
    const wrapper = mount(DataProductConsumerDetail, {
      props: { productId: 30 },
    })
    await flushPromises()
    expect(wrapper.get('.data-quality-card').text()).toContain('96%')
    expect(wrapper.get('.data-quality-card').text()).toContain('Insufficient coverage')
    expect(wrapper.get('.data-quality-card').text()).toContain('1 of 3 Assets assessed')
    expect(wrapper.find('.data-quality-card__progress').exists()).toBe(true)
    // A spoken score or missing assessment must identify the same action as its visible label.
    const scores = wrapper.findAll('.data-assets-table__quality')
    for (const score of scores) {
      expect(score.attributes('aria-label')).toContain(score.text())
    }
    expect(scores.map((item) => item.text())).toEqual(['96%', 'Not assessed', 'Not assessed'])
    wrapper.unmount()
  })

  it('renders the empty quality state without a progress bar and supports retry', async () => {
    setupFetch(false, [assetLink], 0, 1)
    const wrapper = mount(DataProductConsumerDetail, { props: { productId: 30 } })
    await flushPromises()

    expect(wrapper.get('.data-quality-card').text()).toContain('Data quality could not be loaded.')
    await wrapper.get('.data-quality-card__retry').trigger('click')
    await flushPromises()
    expect(wrapper.get('.data-quality-card').text()).toContain('Not assessed')
    expect(wrapper.find('.data-quality-card__progress').exists()).toBe(false)
    expect(wrapper.find('.data-assets-table__quality').text()).toBe('Not assessed')
    wrapper.unmount()
  })

  it('shows physical Asset icons, including folders for Directories', async () => {
    // Product consumers recognize each Asset by its physical type, as they do in the catalogue.
    const assetTypes = ['Column', 'Table', 'Database', 'Directory']
    const assets = assetTypes.map((assetType, index) => ({
      ...assetLink,
      id: assetLink.id + index,
      asset_type_name: assetType,
    }))
    setupFetch(false, assets)
    const wrapper = mount(DataProductConsumerDetail, { props: { productId: 30 } })
    await flushPromises()

    expect(
      wrapper
        .findAll('.data-assets-table__icon [data-entity-icon]')
        .map((icon) => icon.attributes('data-entity-icon')),
    ).toEqual(['column', 'table', 'database', 'directory'])
    expect(wrapper.find('.data-assets-table__icon svg.lucide-folder').exists()).toBe(true)
    for (const label of assetTypes)
      expect(wrapper.get('.data-assets-table tbody').text()).toContain(label)
    wrapper.unmount()
  })

  it('toggles favorites and navigates to the contract request from the header', async () => {
    setupFetch()
    const wrapper = mount(DataProductConsumerDetail, { props: { productId: 30 } })
    await flushPromises()
    const actions = wrapper.get('.data-product-hero .data-product-actions')
    expect(actions.find('.actions-dropdown').exists()).toBe(false)
    await actions.get('.actions-trigger').trigger('click')
    expect(actions.text()).toContain('Request access')

    await actions.get('.favorite-button').trigger('click')
    await flushPromises()
    expect(actions.find('.actions-dropdown').exists()).toBe(false)
    await actions.get('.actions-trigger').trigger('click')
    expect(actions.get('.favorite-button').text()).toBe('Added to favorites')
    expect(actions.get('.favorite-button').attributes('aria-checked')).toBe('true')

    await actions.get('.request-access-button').trigger('click')
    await flushPromises()
    expect(wrapper.emitted('navigate')).toEqual([['data-use-contracts/request?dataProductId=30']])
    expect(actions.find('.actions-dropdown').exists()).toBe(false)
    wrapper.unmount()
  })

  it('dismisses the actions menu with Escape and an outside pointer press', async () => {
    // Visitors can leave Product actions without selecting an item or losing the page context.
    setupFetch()
    const wrapper = mount(DataProductConsumerDetail, { props: { productId: 30 } })
    await flushPromises()
    const trigger = wrapper.get('.actions-trigger')
    await trigger.trigger('click')
    expect(trigger.attributes('aria-expanded')).toBe('true')
    await wrapper.get('.actions-dropdown').trigger('keydown', { key: 'Escape' })
    expect(wrapper.find('.actions-dropdown').exists()).toBe(false)
    await trigger.trigger('click')
    document.body.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }))
    await flushPromises()
    expect(wrapper.find('.actions-dropdown').exists()).toBe(false)
    wrapper.unmount()
  })

  it('shows certification as a positive status when the API value is true', async () => {
    setupFetch(true)
    const wrapper = mount(DataProductConsumerDetail, { props: { productId: 30 } })
    await flushPromises()
    expect(wrapper.get('.certification-badge').text()).toContain('Certified')
    expect(wrapper.get('.certification-badge').classes()).toContain(
      'certification-badge--certified',
    )
  })
})

it('shares Product and linked Asset batch results and denies reader management', async () => {
  // A Product never borrows confidentiality from its Asset row in the browser.
  setupFetch()
  const wrapper = mount(DataProductConsumerDetail, { props: { productId: 30 } })
  await flushPromises()
  expect(wrapper.find('.classification-card').exists()).toBe(true)
  expect(wrapper.find('.classification-card').text()).not.toContain('Manage classification')
  expect(wrapper.find('.data-assets-table [data-classification="UNCLASSIFIED"]').exists()).toBe(
    true,
  )
  expect(classifications.getEffectiveClassifications).toHaveBeenLastCalledWith(
    [
      { target_type: 'DATA_PRODUCT', target_id: 30 },
      { target_type: 'DATA_ASSET', target_id: 5 },
    ],
    expect.any(AbortSignal),
  )
  wrapper.unmount()
})

it('exposes reporting only to enabled signed-in people', async () => {
  // Header affordances mirror the server intake policy without changing Product access or favorites.
  setupFetch()
  const currentUser = {
    id: 1,
    username: 'reporter',
    firstname: 'Issue',
    lastname: 'Reporter',
    email: 'reporter@example.test',
    role: 'guest' as const,
    is_disabled: false,
    roles_and_responsibilities: [],
  }
  const wrapper = mount(DataProductConsumerDetail, { props: { productId: 30 } })
  try {
    await flushPromises()
    expect(wrapper.find('[data-testid="report-product-issue"]').exists()).toBe(false)
    await wrapper.setProps({ currentUser })
    await flushPromises()
    await wrapper.get('.actions-trigger').trigger('click')
    expect(wrapper.find('[data-testid="report-product-issue"]').exists()).toBe(true)
    await wrapper.setProps({ currentUser: { ...currentUser, is_disabled: true } })
    await flushPromises()
    expect(wrapper.find('[data-testid="report-product-issue"]').exists()).toBe(false)
  } finally {
    wrapper.unmount()
  }
})

it('loads Explorer lazily for the exact Product and follows tab URL state', async () => {
  // Inspector selection uses the reusable graph; opening the tab keeps the surrounding Product visit.
  setupFetch()
  const wrapper = mount(DataProductConsumerDetail, {
    props: { productId: 30, routeQuery: '' },
    global: {
      stubs: {
        DataExplorer: {
          name: 'DataExplorer',
          props: ['rootId', 'adapter'],
          template: '<div data-product-explorer>{{ rootId }}</div>',
        },
      },
    },
  })
  await flushPromises()
  expect(wrapper.find('[data-product-explorer]').exists()).toBe(false)
  await wrapper.get('#product-tab-explorer').trigger('click')
  await flushPromises()
  expect(wrapper.get('[data-product-explorer]').text()).toBe('30')
  expect(location.hash).toBe('#products/30?tab=explorer')
  expect(wrapper.find('.data-product-sidebar').exists()).toBe(false)
  await wrapper.setProps({ routeQuery: 'tab=explorer' })
  await wrapper.setProps({ routeQuery: '' })
  expect(wrapper.get('#product-tab-overview').attributes('aria-selected')).toBe('true')
  await wrapper.setProps({ routeQuery: 'tab=explorer' })
  expect(wrapper.get('#product-tab-explorer').attributes('aria-selected')).toBe('true')
  wrapper.unmount()
})

it('lets anonymous readers follow the Product Explorer tab and deep link', async () => {
  // Product exploration is public while governed contract actions retain their own access checks.
  setupFetch()
  const fallback = fetch
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL, init?: RequestInit) =>
      fallback(String(input).replace('/api/public/', '/api/'), init),
    ),
  )
  setAnonymousVisitor(true)
  const wrapper = mount(DataProductConsumerDetail, {
    props: { productId: 30, routeQuery: 'tab=explorer' },
    global: { stubs: { DataExplorer: { template: '<div data-public-explorer />' } } },
  })
  try {
    await flushPromises()
    expect(wrapper.find('[data-public-explorer]').exists()).toBe(true)
    await wrapper.get('#product-tab-overview').trigger('click')
    await wrapper.get('#product-tab-explorer').trigger('click')
    await flushPromises()
    expect(wrapper.get('#product-tab-explorer').attributes('aria-selected')).toBe('true')
  } finally {
    wrapper.unmount()
    setAnonymousVisitor(false)
  }
})
