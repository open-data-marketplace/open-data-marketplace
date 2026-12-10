import { getEffectiveCapabilities } from '../../services/authorization'
import { onSignInRequested, setAnonymousVisitor } from '../../services/accessState'
import { directoryResponse } from '../../testUtils'
import { flushAsyncViews as flushPromises } from '../../testUtils'
import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DataAssetDetailPage from './DataAssetDetailPage.vue'
import ReportIssueDialog from '../data_issues/ReportIssueDialog.vue'
import { chooseSelectOption } from '../../testUtils'
import type { User } from '../../services/auth'
import type { ElkNode } from 'elkjs/lib/elk-api.js'
import { aggregateFixture } from '../data_quality/qualityFixtures'

vi.mock('elkjs/lib/elk-api.js', () => ({
  // jsdom exercises lazy loading and API integration; Playwright covers the real layout worker.
  default: class {
    async layout(graph: ElkNode) {
      return graph
    }
    terminateWorker = vi.fn()
  },
}))

vi.mock('../../services/authorization', () => ({ getEffectiveCapabilities: vi.fn() }))
vi.mock('../data_quality/AssetDataQualityPanel.vue', () => ({
  __esModule: true,
  default: {
    name: 'AssetDataQualityPanel',
    props: ['assetId'],
    template: '<div data-quality-panel>Quality for {{ assetId }}</div>',
  },
}))
vi.mock('../explorer/DataExplorer.vue', () => ({
  __esModule: true,
  // Detail-page tests cover lazy tab routing; the panel has its own API and graph tests.
  default: {
    props: ['rootId', 'adapter'],
    template: '<div data-explorer-panel>Explorer for {{ rootId }}</div>',
  },
}))
beforeEach(() => {
  setAnonymousVisitor(false)
  // Capabilities are authoritative even when a person's platform role is Guest.
  vi.mocked(getEffectiveCapabilities).mockImplementation(async (resourceType) => ({
    resource_type: resourceType,
    create: resourceType === 'data_issue',
    edit: false,
  }))
})

const owner = {
  id: 7,
  username: 'alex.owner',
  firstname: 'Alex',
  lastname: 'Owner',
  email: 'alex@example.test',
  role: 'guest',
  roles_and_responsibilities: [],
}
const member: User = { ...owner, role: 'guest', is_disabled: false }
const reportDomain = {
  id: 2,
  name: 'Customer',
  description: 'Customer data',
  functional_owner_id: 7,
  icon: 'database',
}
const reportSource = {
  id: 3,
  name: 'Customer warehouse',
  application_domain_id: 8,
  application_domain_name: 'Customer applications',
  data_domain_id: reportDomain.id,
  data_domain_name: reportDomain.name,
}
const assignment = {
  owner,
  owner_since: '2026-10-01T12:00:00',
  asset_id: 2,
  asset_name: 'Customer database',
}

const attributeType = {
  id: 21,
  asset_type_id: 7,
  code: 'data_type',
  name: 'Data type',
  description: null,
  data_type: 'string',
  is_required: false,
  is_multi_value: false,
  default_value: null,
  sort_order: 0,
  is_active: true,
  created_at: '2026-10-01T00:00:00Z',
  updated_at: '2026-10-01T00:00:00Z',
}

function summary(overrides: Record<string, unknown> = {}) {
  return {
    id: 8,
    asset_type_id: 7,
    name: 'customer_id',
    display_name: null,
    description: 'Unique customer identifier',
    status: 'active',
    external_qualified_name: 'warehouse.customer.customer_id',
    asset_type: { id: 7, code: 'column', name: 'Column', icon: null },
    attributes: {
      items: [{ attribute_type: attributeType, value: 'bigint' }],
      missing_required_codes: [],
    },
    ...overrides,
  }
}

function relationship(targetAsset = summary()) {
  const source = summary({
    id: 5,
    asset_type_id: 4,
    name: 'customer',
    description: null,
    external_qualified_name: 'warehouse.customer',
    asset_type: { id: 4, code: 'table', name: 'Table', icon: null },
    attributes: null,
  })
  return {
    id: 12,
    relationship_type_id: 1,
    source_asset_id: 5,
    target_asset_id: targetAsset.id,
    metadata_json: null,
    relationship_type: {
      id: 1,
      code: 'contains',
      name: 'Contains',
      description: 'Contains',
      allow_self: false,
      is_active: true,
      is_system_default: true,
      constraints: [],
      created_at: '2026-10-01T00:00:00Z',
      updated_at: '2026-10-01T00:00:00Z',
    },
    source_asset: source,
    target_asset: targetAsset,
    created_at: '2026-10-01T00:00:00Z',
    updated_at: '2026-10-01T00:00:00Z',
  }
}

function assetDetail(overrides: Record<string, unknown> = {}) {
  return {
    id: 5,
    asset_type_id: 4,
    name: 'customer',
    display_name: 'Customer table',
    description: 'A real table description.',
    status: 'active',
    origin: 'discovered',
    source_system_id: 3,
    external_id: 'table-5',
    external_qualified_name: 'warehouse.customer',
    external_url: null,
    metadata_json: null,
    data_owner_id: null,
    data_owner_since: null,
    ownership: { effective: null, conflicts: [] },
    created_at: '2026-10-01T00:00:00Z',
    updated_at: '2026-10-02T00:00:00Z',
    first_discovered_at: '2026-10-01T00:00:00Z',
    last_seen_at: '2026-10-02T00:00:00Z',
    metadata_updated_at: '2026-10-02T00:00:00Z',
    asset_type: { id: 4, code: 'table', name: 'Table', icon: null },
    source_system: {
      id: 3,
      code: 'warehouse',
      name: 'Customer warehouse',
      source_type: 'mysql',
      environment: null,
      is_active: true,
    },
    attributes: {
      items: [
        {
          attribute_type: {
            ...attributeType,
            id: 20,
            asset_type_id: 4,
            code: 'table_type',
            name: 'Table type',
          },
          value: 'BASE TABLE',
        },
      ],
      missing_required_codes: [],
    },
    relationships: null,
    data_product: {
      id: 15,
      name: 'Customer 360',
      definition: 'Trusted customer data for discovery.',
    },
    ...overrides,
  }
}

function setup(detail = assetDetail(), outgoing = [relationship()], source = reportSource) {
  const fetch = vi.fn((input: RequestInfo | URL) => {
    const url = new URL(String(input).replace('/api/public/', '/api/'), 'http://localhost')
    const response =
      url.pathname === '/api/assets/5'
        ? detail
        : url.pathname === '/api/source-systems/3'
          ? source
          : url.pathname === '/api/domains/2'
            ? reportDomain
            : url.pathname === '/api/domains'
              ? [reportDomain]
              : url.pathname === '/api/assets/5/relationships'
                ? {
                    items: url.searchParams.get('direction') === 'outgoing' ? outgoing : [],
                    total: url.searchParams.get('direction') === 'outgoing' ? outgoing.length : 0,
                  }
                : url.pathname === '/api/assets/5/data-quality/aggregate'
                  ? aggregateFixture()
                  : url.pathname === '/api/assets/5/business-terms'
                    ? []
                    : {}
    return Promise.resolve(
      new Response(JSON.stringify(response), {
        headers: { 'Content-Type': 'application/json' },
      }),
    )
  })
  vi.stubGlobal('fetch', fetch)
  return fetch
}

afterEach(() => {
  setAnonymousVisitor(false)
  vi.unstubAllGlobals()
})

describe('DataAssetDetailPage', () => {
  it.each(['catalog', 'database', 'schema', 'table', 'view', 'column'])(
    'shows physical details before Data products on a %s overview',
    async (code) => {
      // Readers see the Asset's own description, properties and contents before its product memberships.
      setup(assetDetail({ asset_type: { id: 2, code, name: code, icon: null } }))
      const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
      await flushPromises()
      // Every Asset uses one compact identity row; Source context stays in the overview rail.
      const hero = wrapper.get('.asset-detail-hero')
      expect(hero.find('.page-header__eyebrow').exists()).toBe(false)
      expect(hero.find('.asset-detail-hero__source').exists()).toBe(false)
      expect(hero.get('.asset-detail-hero__badges .asset-detail-type-pill').text()).toBe(code)
      const cards = wrapper.get('.asset-detail-overview__main').findAll(':scope > article')
      expect(cards[cards.length - 1]?.classes()).toContain('asset-detail-product-card')
      // Compact overviews use the catalogue's product identity; other layouts retain their text heading.
      const productIcon = wrapper.find(
        '.asset-detail-product-card .asset-column-card-icon .entity-icon',
      )
      const hasProductIcon = ['database', 'schema', 'table', 'column'].includes(code)
      expect(productIcon.exists()).toBe(hasProductIcon)
      if (hasProductIcon) {
        expect(productIcon.attributes('data-entity-type')).toBe('data_product')
        expect(productIcon.attributes('data-entity-icon')).toBe('package')
        expect(productIcon.attributes('aria-hidden')).toBe('true')
        // About, Product memberships and Comments share one blue section-mark treatment.
        expect(wrapper.findAll('.asset-column-card-icon')).toHaveLength(3)
        expect(
          productIcon.element.parentElement?.classList.contains('asset-column-card-icon'),
        ).toBe(true)
      }
      expect(cards[0]?.get('h2').text()).toBe(
        code === 'column'
          ? 'About this column'
          : code === 'table'
            ? 'About this table'
            : ['database', 'schema'].includes(code)
              ? `About this ${code}`
              : 'About this data asset',
      )
      wrapper.unmount()
    },
  )
  it.each([1, 2, 3, 4])('links all %i product memberships from both views', async (count) => {
    // Each major version stays independently discoverable from the overview and product tab.
    const products = Array.from({ length: count }, (_, index) => ({
      id: 20 + index,
      name: 'Customer 360',
      definition: `Description for version ${index + 1}.`,
      major_version: index + 1,
    }))
    setup(assetDetail({ data_products: products }))
    const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
    await flushPromises()

    const overview = wrapper.get('.asset-detail-product-card')
    expect(overview.text().includes('Shared within one product family')).toBe(count > 1)
    const overviewCards = overview.findAll('a[href^="#products/"]')
    expect(overviewCards).toHaveLength(count)
    for (const [index, product] of products.entries()) {
      const card = overviewCards[index]
      expect(card.attributes('href')).toBe(`#products/${product.id}`)
      expect(card.get('h3').text()).toContain(`v${product.major_version}`)
      expect(card.text()).toContain(product.definition)
      expect(card.text()).toContain('View data product')
      expect(card.get('.entity-icon').attributes('data-entity-icon')).toBe('package')
    }

    await wrapper.get('#asset-tab-data-product').trigger('click')
    const tab = wrapper.get('#asset-panel-data-product')
    expect(tab.findAll('a[href^="#products/"]').map((card) => card.attributes('href'))).toEqual(
      products.map((product) => `#products/${product.id}`),
    )
    expect(tab.text().includes('separate major-version memberships')).toBe(count > 1)
    wrapper.unmount()
  })

  it('places the API hierarchy before quality without fetching individual ancestors', async () => {
    // The optional context uses the primary detail response and preserves existing sidebar order.
    const fetch = setup(
      assetDetail({
        hierarchy: [
          { id: 3, type: 'source_system', label: 'Source system', name: 'Warehouse' },
          { id: 5, type: 'table', label: 'Table', name: 'Customer table', is_current: true },
        ],
      }),
    )
    const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
    await flushPromises()
    const sidebar = wrapper.get('.asset-detail-overview__sidebar')
    expect(
      sidebar
        .findAll('h2')
        .slice(0, 4)
        .map((heading) => heading.text()),
    ).toEqual(['Data hierarchy', 'Data quality', 'Ownership', 'Data classification'])
    expect(sidebar.get('.asset-hierarchy a').attributes('href')).toBe(
      '#admin/technical-metadata/source-systems/3',
    )
    const breadcrumb = wrapper.get('.app-breadcrumb')
    expect(breadcrumb.findAll('.app-breadcrumb__label').map((item) => item.text())).toEqual([
      'Home',
      'Data assets',
      'Customer table',
    ])
    expect(breadcrumb.find('a[href="#admin/technical-metadata/source-systems/3"]').exists()).toBe(
      false,
    )
    expect(fetch.mock.calls.some(([url]) => String(url).includes('/parents'))).toBe(false)
    await wrapper.get('#asset-tab-properties').trigger('click')
    expect(wrapper.find('.asset-hierarchy').exists()).toBe(false)
  })

  it('uses the Volume glyph for an ancestor and the Folder glyph for the current Asset', async () => {
    // The breadcrumb and hierarchy must keep the same physical icons for storage Assets.
    setup(
      assetDetail({
        asset_type: { id: 16, code: 'directory', name: 'Directory', icon: null },
        hierarchy: [
          { id: 4, type: 'volume', label: 'Volume', name: 'Finance storage' },
          { id: 5, type: 'directory', label: 'Directory', name: 'Reports', is_current: true },
        ],
      }),
    )
    const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
    await flushPromises()
    for (const selector of ['.app-breadcrumb', '.asset-hierarchy']) {
      const region = wrapper.get(selector)
      expect(region.find('a[href="#assets/4"] svg.lucide-hard-drive').exists()).toBe(true)
      expect(region.find('[aria-current="page"] svg.lucide-folder').exists()).toBe(true)
    }
    wrapper.unmount()
  })

  it('adds linked database and schema assets to catalog overviews without changing other relationships', async () => {
    const schema = relationship(
      summary({
        id: 21,
        name: 'customer_core',
        display_name: 'Customer core',
        asset_type: { id: 2, code: 'schema', name: 'Schema', icon: null },
      }),
    )
    const database = {
      ...relationship(
        summary({
          id: 22,
          name: 'warehouse',
          status: 'missing',
          asset_type: { id: 3, code: 'database', name: 'Database', icon: null },
        }),
      ),
      id: 13,
    }
    const fetch = setup(
      assetDetail({ asset_type: { id: 1, code: 'catalog', name: 'Catalog', icon: null } }),
      [schema, database],
    )
    const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
    await flushPromises()
    const inventory = wrapper.get('[aria-label="Catalog databases and schemas"]')
    expect(inventory.findAll('tbody tr')).toHaveLength(2)
    expect(inventory.get('a[href="#assets/21"]').text()).toBe('Customer core')
    expect(inventory.get('a[href="#assets/22"]').text()).toBe('warehouse')
    expect(inventory.text()).toContain('Missing from source')
    expect(fetch.mock.calls.map(([url]) => String(url))).toContain(
      '/api/assets/5/relationships?direction=outgoing&offset=0&limit=10&relationship_type_code=contains&target_asset_type_codes=database&target_asset_type_codes=schema',
    )
    expect(fetch.mock.calls.map(([url]) => String(url))).toContain(
      '/api/assets/5/relationships?direction=outgoing&offset=0&limit=10',
    )
    wrapper.unmount()
  })

  it('keeps catalog containment failures retryable and distinguishes an empty catalog', async () => {
    const fetch = setup(
      assetDetail({ asset_type: { id: 1, code: 'catalog', name: 'Catalog', icon: null } }),
      [],
    )
    const original = fetch.getMockImplementation()!
    let fail = true
    fetch.mockImplementation((input) =>
      String(input).includes('relationship_type_code=contains') && fail
        ? Promise.resolve(new Response('{}', { status: 503 }))
        : original(input),
    )
    const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
    await flushPromises()
    const card = wrapper.get('[aria-labelledby="asset-contents-heading"]')
    expect(card.get('[role="alert"]').text()).toContain('Databases and schemas could not be loaded')
    expect(card.text()).not.toContain('No databases or schemas')
    fail = false
    await card.get('button').trigger('click')
    await flushPromises()
    expect(card.text()).toContain('No databases or schemas are linked to this catalog.')
    wrapper.unmount()
  })

  it('does not request catalog containers for table overviews', async () => {
    const fetch = setup()
    const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
    await flushPromises()
    expect(wrapper.find('[aria-labelledby="asset-contents-heading"]').exists()).toBe(false)
    expect(fetch.mock.calls.some(([url]) => String(url).includes('target_asset_type_codes'))).toBe(
      false,
    )
    expect(wrapper.find('[aria-label="Column metadata"]').exists()).toBe(true)
    wrapper.unmount()
  })

  it.each(['database', 'schema'])('lists contained tables on a %s overview', async (code) => {
    const table = relationship(
      summary({
        id: 21,
        name: 'customers',
        display_name: 'Customer profiles',
        asset_type: { id: 4, code: 'table', name: 'Table', icon: null },
      }),
    )
    const fetch = setup(assetDetail({ asset_type: { id: 2, code, name: code, icon: null } }), [
      table,
    ])
    const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
    await flushPromises()
    const inventory = wrapper.get('[aria-label="Contained tables"]')
    expect(wrapper.get('#asset-contents-heading').text()).toBe('Tables')
    expect(inventory.get('a').attributes('href')).toBe('#assets/21')
    expect(inventory.get('a').text()).toBe('Customer profiles')
    expect(fetch.mock.calls.map(([url]) => String(url))).toContain(
      '/api/assets/5/relationships?direction=outgoing&offset=0&limit=10&relationship_type_code=contains&target_asset_type_codes=table',
    )
    wrapper.unmount()
  })

  it('keeps table inventory failures retryable and reports empty schemas', async () => {
    const fetch = setup(
      assetDetail({ asset_type: { id: 2, code: 'schema', name: 'Schema', icon: null } }),
      [],
    )
    const original = fetch.getMockImplementation()!
    let fail = true
    fetch.mockImplementation((input) =>
      fail && String(input).includes('target_asset_type_codes=table')
        ? Promise.resolve(new Response('{}', { status: 503 }))
        : original(input),
    )
    const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
    await flushPromises()
    const card = wrapper.get('[aria-labelledby="asset-contents-heading"]')
    expect(card.get('[role="alert"]').text()).toContain('Tables could not be loaded')
    fail = false
    await card.get('button').trigger('click')
    await flushPromises()
    expect(card.text()).toContain('No tables are linked to this schema.')
    wrapper.unmount()
  })

  it.each([
    ['manual', true, true, true],
    ['manual', true, false, false],
    ['manual', false, true, false],
    ['mysql', true, true, false],
  ])(
    'limits Column editing to active Manual sources with edit permission (%s)',
    async (sourceType, active, edit, expected) => {
      // Keep the entry point hidden when the server would reject the editor request.
      setup(
        assetDetail({
          external_id: null,
          external_qualified_name: 'manual://warehouse/customer',
          source_system: {
            id: 3,
            name: 'Customer warehouse',
            code: 'warehouse',
            source_type: sourceType,
            is_active: active,
            environment: null,
          },
        }),
      )
      vi.mocked(getEffectiveCapabilities).mockResolvedValue({ resource_type: 'data_asset', edit })
      const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
      await flushPromises()
      expect(wrapper.findAll('button').some((button) => button.text() === 'Edit columns')).toBe(
        expected,
      )
      wrapper.unmount()
    },
  )
  it('offers definition downloads to signed-in readers and imports only to Asset managers', async () => {
    // Bulk definitions use the same server-resolved edit capability as the ordinary Asset editor.
    setup()
    vi.mocked(getEffectiveCapabilities).mockResolvedValue({
      resource_type: 'data_asset',
      edit: false,
    })
    const reader = mount(DataAssetDetailPage, { props: { assetId: 5, currentUser: member } })
    await flushPromises()
    await reader.get('.actions-trigger').trigger('click')
    expect(reader.text()).toContain('Export definitions')
    expect(reader.text()).not.toContain('Import definitions')
    reader.unmount()
    vi.mocked(getEffectiveCapabilities).mockResolvedValue({
      resource_type: 'data_asset',
      edit: true,
    })
    const manager = mount(DataAssetDetailPage, { props: { assetId: 5, currentUser: member } })
    await flushPromises()
    await manager.get('.actions-trigger').trigger('click')
    const action = manager
      .findAll('[role="menuitem"]')
      .find((item) => item.text() === 'Import definitions…')!
    await action.trigger('click')
    await flushPromises()
    expect(manager.get('dialog').text()).toContain('Upload an Excel workbook')
    await manager.get('dialog').trigger('cancel')
    await flushPromises()
    expect(manager.find('dialog').exists()).toBe(false)
    manager.unmount()
  })
  it('distinguishes retained missing columns from current columns without removing their history links', async () => {
    // A source-removed column remains navigable for governance history but must not look like current metadata.
    const current = relationship(summary())
    const missing = {
      ...relationship(summary({ id: 9, name: 'retired_code', status: 'missing' })),
      id: 13,
    }
    setup(assetDetail(), [current, missing])
    const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
    await flushPromises()
    const rows = wrapper.findAll('.asset-detail-columns tbody tr')
    expect(rows).toHaveLength(2)
    expect(rows[0].text()).not.toContain('Missing from source')
    expect(rows[1].text()).toContain('Missing from source')
    expect(rows[1].get('a').attributes('href')).toBe('#assets/9')
    expect(wrapper.get('[aria-label="Column metadata"]').attributes('tabindex')).toBe('0')
    wrapper.unmount()
  })

  it('shows a view effective domain and delegated assignment independently of source defaults', async () => {
    // Views expose the persisted resolver result alongside their physical columns and containment.
    setup(
      assetDetail({
        asset_type: { id: 6, code: 'view', name: 'View', icon: null },
        resolved_domain_kind: 'domain',
        effective_data_domain_id: 2,
        assignment_origin: 'group_rule',
        filter_group_id: 1,
        filter_group_policy_id: 7,
      }),
    )
    const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
    await flushPromises()
    expect(wrapper.text()).toContain('Effective data domain')
    expect(wrapper.text()).toContain('Customer')
    expect(wrapper.text()).toContain('Filter Group rule · group #1 · policy #7')
    wrapper.unmount()
  })

  it('uses the full-width asset hero with integrated breadcrumbs and the shared physical-type icon', async () => {
    setup()
    const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
    await flushPromises()
    const hero = wrapper.get('.marketplace-page-frame > .entity-hero--bleed')
    expect(hero.attributes('data-hero-family')).toBe('asset')
    expect(hero.attributes('data-hero-variant')).toBe('neutral')
    expect(hero.attributes('data-entity-emphasis')).toBe('detail')
    expect(hero.attributes('style')).not.toContain('--entity-hero-image')
    expect(hero.find('.container.page-header--hero.page-header--browse').exists()).toBe(true)
    expect(hero.get('.app-breadcrumb--overlay').attributes('data-breadcrumb-placement')).toBe(
      'integrated',
    )
    expect(hero.get('.marketplace-page-header').attributes('data-header-variant')).toBe('banner')
    expect(hero.get('.entity-hero-icon').classes()).toEqual(
      expect.arrayContaining(['entity-icon--soft', 'entity-icon--xl']),
    )
    expect(hero.get('.entity-hero-icon').attributes('data-asset-kind')).toBe('table')
    expect(hero.get('h1').attributes('id')).toBe('asset-detail-title')
    expect(wrapper.findAll('h1')).toHaveLength(1)
    expect(wrapper.findAll('.app-breadcrumb')).toHaveLength(1)
    expect(
      wrapper.get('.asset-detail-navigation').element.closest('.marketplace-page-frame__content'),
    ).not.toBeNull()
    await wrapper.get('#asset-tab-lineage').trigger('click')
    await flushPromises()
    expect(wrapper.find('.entity-hero--bleed .app-breadcrumb--overlay').exists()).toBe(true)
    expect(wrapper.get('.app-breadcrumb [aria-current="page"]').text()).toBe('Customer table')
    // Technical lineage shares the same bounded navigation and body as the other Asset tabs.
    expect(wrapper.get('.asset-detail-navigation').classes()).not.toContain(
      'marketplace-container--workspace',
    )
    expect(
      wrapper.get('#asset-panel-lineage').element.closest('.container')?.classList,
    ).not.toContain('marketplace-container--workspace')
    expect(wrapper.get('.entity-hero--bleed > .container').classes()).not.toContain(
      'marketplace-container--workspace',
    )
    wrapper.unmount()
  })

  it('positions shared effective quality above Ownership and opens the quality tab', async () => {
    const fetch = setup()
    const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
    await flushPromises()
    const sidebar = wrapper.get('.asset-detail-overview__sidebar')
    expect(sidebar.findAll('article')[0].classes()).toContain('data-quality-card')
    expect(sidebar.findAll('article')[1].text()).toContain('Ownership')
    expect(sidebar.text()).toContain('Aggregated from 2 descendant')
    await sidebar.get('.data-quality-card__link').trigger('click')
    await flushPromises()
    expect(wrapper.get('#asset-tab-data-quality').attributes('aria-selected')).toBe('true')
    expect(
      fetch.mock.calls.filter(([url]) => String(url).includes('/data-quality/aggregate')),
    ).toHaveLength(1)
    wrapper.unmount()
  })
  it('places Data Explorer after Data quality and preserves the panel when visiting another tab', async () => {
    setup()
    window.history.replaceState(null, '', '/#assets/5')
    // The visibility assertion needs a connected element so jsdom resolves its styles.
    const wrapper = mount(DataAssetDetailPage, {
      attachTo: document.body,
      props: { assetId: 5 },
    })
    await flushPromises()
    expect(wrapper.find('[data-quality-panel]').exists()).toBe(false)
    const labels = wrapper.findAll('[role="tab"]').map((tab) => tab.text())
    expect(labels.indexOf('Data quality')).toBe(labels.indexOf('Lineage') + 1)
    expect(labels.indexOf('Data Explorer')).toBe(labels.indexOf('Data quality') + 1)
    await wrapper.get('#asset-tab-data-quality').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-quality-panel]').text()).toContain('Quality for 5')
    expect(location.hash).toBe('#assets/5?tab=data-quality')
    await wrapper.setProps({ routeQuery: 'tab=data-quality' })
    await wrapper.get('#asset-tab-ownership').trigger('click')
    await wrapper.setProps({ routeQuery: '' })
    expect(wrapper.get('#asset-tab-ownership').attributes('aria-selected')).toBe('true')
    expect(wrapper.get('#asset-panel-data-quality').isVisible()).toBe(false)
    await wrapper.get('#asset-tab-data-quality').trigger('click')
    expect(wrapper.get('#asset-tab-data-quality').attributes('aria-selected')).toBe('true')
    expect(wrapper.get('#asset-panel-data-quality').attributes('style')).not.toContain(
      'display: none',
    )
    wrapper.unmount()
    window.history.replaceState(null, '', '/')
  })
  it('lazy-loads Data Explorer and follows same-asset deep-link changes', async () => {
    // Data Explorer shares the existing tab/hash contract without loading before selection.
    setup()
    window.history.replaceState(null, '', '/#assets/5')
    const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
    await flushPromises()
    expect(wrapper.find('[data-explorer-panel]').exists()).toBe(false)
    expect(wrapper.find('#asset-tab-linkage').exists()).toBe(false)
    await wrapper.get('#asset-tab-explorer').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-explorer-panel]').text()).toContain('Explorer for 5')
    expect(location.hash).toBe('#assets/5?tab=explorer')
    // Data Explorer aligns its navigation and graph with the standard Asset page content width.
    expect(wrapper.get('.entity-hero--bleed .app-breadcrumb [aria-current="page"]').text()).toBe(
      'Customer table',
    )
    expect(wrapper.get('.asset-detail-navigation').classes()).not.toContain(
      'marketplace-container--workspace',
    )
    expect(
      wrapper.get('[data-explorer-panel]').element.closest('.container')?.classList,
    ).not.toContain('marketplace-container--workspace')
    await wrapper.setProps({ routeQuery: 'tab=explorer' })
    await wrapper.setProps({ routeQuery: '' })
    expect(wrapper.get('#asset-tab-overview').attributes('aria-selected')).toBe('true')
    await wrapper.setProps({ routeQuery: 'tab=explorer' })
    await flushPromises()
    expect(wrapper.get('#asset-tab-explorer').attributes('aria-selected')).toBe('true')
    wrapper.unmount()
  })

  it('opens the Explorer deep link and tab for an anonymous visitor', async () => {
    // Public metadata exploration stays available without opening a sign-in prompt.
    setAnonymousVisitor(true)
    setup()
    const wrapper = mount(DataAssetDetailPage, {
      props: { assetId: 5, routeQuery: 'tab=explorer' },
    })
    await flushPromises()
    expect(wrapper.get('#asset-tab-explorer').attributes('aria-selected')).toBe('true')
    await wrapper.get('#asset-tab-overview').trigger('click')
    await wrapper.get('#asset-tab-explorer').trigger('click')
    expect(wrapper.find('[data-explorer-panel]').exists()).toBe(true)
    wrapper.unmount()
  })

  it('opens the quality deep link immediately for an anonymous visitor', async () => {
    setAnonymousVisitor(true)
    setup()
    const wrapper = mount(DataAssetDetailPage, {
      props: { assetId: 5, routeQuery: 'tab=data-quality' },
    })
    await flushPromises()
    expect(wrapper.get('#asset-tab-data-quality').attributes('aria-selected')).toBe('true')
    expect(wrapper.get('[data-quality-panel]').text()).toContain('Quality for 5')
    wrapper.unmount()
  })

  it.each([assignment, { ...assignment, asset_id: null, asset_name: null }])(
    'shows public ownership without requiring sign-in, including a protected assigning ancestor',
    async (publicAssignment) => {
      // Public contacts stay linked even when the assigning Asset cannot be disclosed.
      setAnonymousVisitor(true)
      const fetch = setup(
        assetDetail({ ownership: { effective: publicAssignment, conflicts: [] } }),
      )
      const signIn = vi.fn()
      const stop = onSignInRequested(signIn)
      const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
      try {
        await flushPromises()
        expect(wrapper.get('a[href="#users/7"]').text()).toBe('Alex Owner')
        expect(wrapper.text()).not.toContain('No Data Owner assigned.')
        await wrapper.get('#asset-tab-ownership').trigger('click')
        const panel = wrapper.get('#asset-panel-ownership')
        expect(panel.get('a[href="#users/7"]').text()).toBe('Alex Owner')
        expect(panel.text()).not.toContain('No Data Owner is assigned')
        expect(panel.find('form').exists()).toBe(false)
        expect(panel.text()).not.toContain('Sign in')
        expect(panel.find('a[href="#assets/null"]').exists()).toBe(false)
        expect(panel.text()).toContain(
          publicAssignment.asset_id ? 'Customer database' : 'another asset',
        )
        expect(signIn).not.toHaveBeenCalled()
        expect(fetch.mock.calls.some(([url]) => String(url).includes('/users'))).toBe(false)
      } finally {
        stop()
        wrapper.unmount()
      }
    },
  )

  it('shows genuinely unassigned ownership to anonymous visitors', async () => {
    setAnonymousVisitor(true)
    setup()
    const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
    await flushPromises()
    expect(wrapper.text()).toContain('No Data Owner assigned.')
    await wrapper.get('#asset-tab-ownership').trigger('click')
    expect(wrapper.get('#asset-panel-ownership').text()).toContain(
      'No Data Owner is assigned to this asset or its ancestors.',
    )
    wrapper.unmount()
  })

  it('shows an edit action only for asset managers and emits the edit request', async () => {
    setup()
    const reader = mount(DataAssetDetailPage, { props: { assetId: 5 } })
    await flushPromises()
    expect(reader.find('.actions-trigger').exists()).toBe(false)
    reader.unmount()

    vi.mocked(getEffectiveCapabilities).mockResolvedValue({
      resource_type: 'data_asset',
      edit: true,
    })
    const manager = mount(DataAssetDetailPage, {
      props: { assetId: 5 },
    })
    await flushPromises()
    await manager.get('.actions-trigger').trigger('click')
    await manager.get('[role="menuitem"]').trigger('click')
    expect(manager.emitted('edit')).toEqual([[]])
    manager.unmount()
  })

  it('offers reporting to signed-in readers and requires a Data Domain for an unlinked Asset', async () => {
    // The Asset identity survives reporting even when no Source System or Product supplies a Domain.
    setup(assetDetail({ source_system_id: null, source_system: null, data_product: null }))
    const wrapper = mount(DataAssetDetailPage, {
      props: { assetId: 5, currentUser: member },
    })
    await flushPromises()
    await wrapper.get('.actions-trigger').trigger('click')
    expect(wrapper.findAll('[role="menuitem"]').map((item) => item.text())).toEqual([
      'Export definitions',
      'Report an issue',
    ])
    await wrapper.get('[data-testid="report-asset-issue"]').trigger('click')
    const dialog = wrapper.getComponent(ReportIssueDialog)
    expect(dialog.props('subject')).toEqual({
      subject_type: 'asset',
      subject_id: 5,
      role: 'PRIMARY',
    })
    await flushPromises()
    expect(dialog.text()).toContain('Responsible Data Domain')
    expect(dialog.text()).toContain('Customer')
    wrapper.unmount()
  })

  it('starts a report from Data Quality with the quality issue type selected', async () => {
    // The Asset's accountable domain controls intake while the Source supplies application context.
    setup(assetDetail({ effective_data_domain_id: reportDomain.id }))
    window.history.replaceState(null, '', '/#assets/5')
    const wrapper = mount(DataAssetDetailPage, {
      props: { assetId: 5, currentUser: member },
    })
    await flushPromises()
    await wrapper.get('#asset-tab-data-quality').trigger('click')
    await wrapper.get('.actions-trigger').trigger('click')
    await wrapper.get('[data-testid="report-asset-issue"]').trigger('click')
    const dialog = wrapper.getComponent(ReportIssueDialog)
    expect(dialog.props('initialCategory')).toBe('QUALITY')
    expect(dialog.props('sourceSystemId')).toBe(3)
    expect(dialog.props('domainId')).toBe(reportDomain.id)
    await flushPromises()
    expect(dialog.text()).toContain('Customer applications')
    expect(dialog.text()).toContain('Customer')
    expect(dialog.text()).not.toContain('Responsible Data Domain')
    wrapper.unmount()
  })

  it('shows source metadata, dynamic properties, column children, and product association', async () => {
    setup()
    const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
    await flushPromises()

    expect(wrapper.get('h1').text()).toBe('Customer table')
    expect(wrapper.text()).toContain('warehouse.customer')
    expect(wrapper.text()).toContain('Customer warehouse')
    expect(wrapper.text()).toContain('A real table description.')
    expect(wrapper.text()).toContain('Active')
    expect(wrapper.text()).toContain('Columns')
    expect(wrapper.text()).toContain('bigint')
    expect(wrapper.text()).toContain('Unique customer identifier')
    expect(wrapper.get('a[href="#products/15"]').text()).toContain('Customer 360')

    // Overview navigation retains the Relationships tab without a duplicate Hierarchy card.
    expect(wrapper.findAll('h2').map((heading) => heading.text())).not.toContain('Hierarchy')
    expect(wrapper.get('#asset-tab-relationships').isVisible()).toBe(true)

    await wrapper.get('#asset-tab-properties').trigger('click')
    expect(wrapper.get('#asset-panel-properties').text()).toContain('BASE TABLE')
    await wrapper.get('#asset-tab-relationships').trigger('click')
    expect(wrapper.get('#asset-panel-relationships').text()).toContain('Outgoing relationships')
    expect(wrapper.get('a[href="#assets/8"]').text()).toBe('customer_id')
    await wrapper.get('#asset-tab-data-product').trigger('click')
    expect(wrapper.get('#asset-panel-data-product').text()).toContain('Trusted customer data')
    expect(wrapper.find('button').text()).not.toContain('Register')
  })

  it.each([
    { definedSize: null, displaySize: '0 bytes' },
    { definedSize: 64, displaySize: '64' },
  ])(
    'shows observed file properties with defined size $definedSize',
    async ({ definedSize, displaySize }) => {
      setup(
        assetDetail({
          name: 'empty.md',
          display_name: null,
          asset_type: { id: 8, code: 'file', name: 'File', icon: null },
          attributes: {
            items: [
              {
                attribute_type: { ...attributeType, code: 'file_size', name: 'File Size' },
                value: definedSize,
              },
            ],
            missing_required_codes: [],
          },
          metadata_json: {
            _source_sync: { properties: { file_size: 0, last_modified: 1796842037000 } },
          },
        }),
      )
      const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
      await flushPromises()

      const overview = wrapper.get('.asset-detail-property-grid')
      expect(overview.findAll('dt').map((item) => item.text())).toEqual([
        'File Size',
        'Last modified',
      ])
      expect(overview.findAll('dd')[0]?.text()).toBe(displaySize)
      expect(overview.findAll('dd')[1]?.text()).not.toBe('—')
      await wrapper.get('#asset-tab-properties').trigger('click')
      expect(wrapper.get('#asset-panel-properties').text()).toContain(displaySize)
      wrapper.unmount()
    },
  )

  it('shows a useful unassigned state and omits unsupported tabs', async () => {
    setup(
      assetDetail({
        description: null,
        attributes: { items: [], missing_required_codes: [] },
        data_product: null,
      }),
      [],
    )
    const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
    await flushPromises()

    expect(wrapper.text()).toContain('No description available.')
    expect(wrapper.text()).toContain('Not assigned to a data product.')
    expect(wrapper.find('#asset-tab-properties').exists()).toBe(false)
    expect(wrapper.find('#asset-tab-relationships').exists()).toBe(false)
    expect(wrapper.find('#asset-tab-data-product').exists()).toBe(false)
    expect(wrapper.find('#asset-tab-lineage').exists()).toBe(true)
  })

  it('uses the standard not-found copy for assets that are no longer visible', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() =>
        Promise.resolve(
          new Response(JSON.stringify({ detail: 'Asset not found' }), {
            status: 404,
            headers: { 'Content-Type': 'application/json' },
          }),
        ),
      ),
    )
    const wrapper = mount(DataAssetDetailPage, { props: { assetId: 404 } })
    await flushPromises()

    expect(wrapper.get('h1').text()).toBe("We couldn't find this page")
    expect(wrapper.text()).toContain("doesn't exist or may have been removed")
    expect(wrapper.get('a[href="#products"]').text()).toBe('Marketplace')
    expect(wrapper.text()).not.toContain('404')
    expect(wrapper.text()).not.toContain('Asset not found')
  })

  it('keeps forbidden Assets distinct from missing Assets', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ detail: 'Forbidden' }, { status: 403 })),
    )
    const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Access denied')
    expect(wrapper.text()).toContain('You do not have permission to view this data asset.')
    expect(wrapper.find('.not-found-card').exists()).toBe(false)
    wrapper.unmount()
  })

  it('displays inherited owner details and source without exposing editing to readers', async () => {
    const fetch = setup(assetDetail({ ownership: { effective: assignment, conflicts: [] } }))
    const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
    await flushPromises()
    expect(wrapper.text()).toContain('Alex Owner')
    await wrapper.get('#asset-tab-ownership').trigger('click')
    const panel = wrapper.get('#asset-panel-ownership')
    expect(panel.get('a[href="#users/7"]').text()).toBe('Alex Owner')
    expect(panel.text()).toContain('Owner since')
    expect(panel.text()).toContain('2026')
    expect(panel.get('a[href="#assets/2"]').text()).toBe('Customer database')
    expect(panel.find('form').exists()).toBe(false)
    expect(fetch.mock.calls.some(([url]) => String(url).endsWith('/users'))).toBe(false)
    await wrapper.get('#asset-tab-ownership').trigger('keydown', { key: 'ArrowLeft' })
    expect(wrapper.get('#asset-tab-overview').attributes('aria-selected')).toBe('true')
  })

  it('loads supported technical lineage only after selecting its tab', async () => {
    const fallback = setup()
    const root = {
      id: 5,
      name: 'customer',
      display_name: 'Customer table',
      asset_type: { id: 4, code: 'table', name: 'Table', icon: null },
      status: 'active',
      source_system: null,
      external_qualified_name: 'warehouse.customer',
      catalog: null,
      schema: null,
      table: null,
      distance: 0,
      direction: 'root',
    }
    const fetch = vi.fn((input: RequestInfo | URL) => {
      const url = new URL(String(input), 'http://localhost')
      if (url.pathname === '/api/assets/5/lineage') {
        const requestedLevel = url.searchParams.get('level') ?? 'table'
        const lineageRoot =
          requestedLevel === 'column'
            ? {
                ...root,
                id: 11,
                name: 'customer_id',
                display_name: 'Customer ID',
                asset_type: { id: 7, code: 'column', name: 'Column', icon: null },
                external_qualified_name: 'warehouse.customer.customer_id',
                schema: { id: 1, name: 'warehouse', display_name: 'Warehouse' },
              }
            : root
        return Promise.resolve(
          new Response(
            JSON.stringify({
              root_asset_id: 5,
              root_asset_type: 'table',
              root_asset: {
                id: 5,
                name: 'customer',
                display_name: 'Customer table',
                asset_type: root.asset_type,
                external_qualified_name: 'warehouse.customer',
              },
              level: requestedLevel,
              direction: 'both',
              depth: 3,
              nodes: [lineageRoot],
              edges: [],
              truncated: false,
            }),
            { headers: { 'Content-Type': 'application/json' } },
          ),
        )
      }
      return fallback(input)
    })
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
    await flushPromises()

    expect(fetch.mock.calls.some(([input]) => String(input).includes('/lineage'))).toBe(false)
    // Hash query navigation can change the selected view while keeping the same Asset mounted.
    await wrapper.setProps({ routeQuery: 'tab=lineage' })
    await flushPromises()

    const lineageRequest = fetch.mock.calls.find(([input]) =>
      String(input).includes('/assets/5/lineage?'),
    )
    expect(lineageRequest).toBeDefined()
    expect(String(lineageRequest?.[0])).toContain('direction=both')
    expect(String(lineageRequest?.[0])).toContain('level=table')
    expect(String(lineageRequest?.[0])).toContain('provider=persisted')
    expect(wrapper.get('#asset-panel-lineage').text()).toContain('No technical lineage recorded')

    await wrapper
      .get('#asset-panel-lineage select[aria-label="Lineage asset level"]')
      .setValue('column')
    await flushPromises()

    const columnRequest = fetch.mock.calls.find(
      ([input]) =>
        String(input).includes('/assets/5/lineage') && String(input).includes('level=column'),
    )
    expect(columnRequest).toBeDefined()
    expect(String(columnRequest?.[0])).toContain('provider=persisted')
    expect(wrapper.get('#lineage-panel-details h3').text()).toBe('Customer ID')
    wrapper.unmount()
  })

  it('requests Databricks lineage provider for Unity Catalog table assets', async () => {
    const fetch = setup(
      assetDetail({
        source_system: {
          id: 3,
          code: 'unity_catalog_dmo_dev',
          name: 'DMO Unity Catalog',
          source_type: 'unity_catalog',
          environment: 'development',
          is_active: true,
        },
      }),
    )
    const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5, routeQuery: 'tab=lineage' } })
    await flushPromises()

    const lineageRequest = fetch.mock.calls.find(([input]) =>
      String(input).includes('/assets/5/lineage?'),
    )
    expect(lineageRequest).toBeDefined()
    expect(String(lineageRequest?.[0])).toContain('provider=databricks')
    wrapper.unmount()
  })

  it('allows asset managers to assign and unset ownership, restoring inherited details', async () => {
    const detail = assetDetail({ ownership: { effective: assignment, conflicts: [] } })
    const fallback = setup(detail)
    const fetch = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const directory = directoryResponse(input, [owner])
      if (directory) return Promise.resolve(directory)
      if (init?.method === 'PATCH') {
        const payload = JSON.parse(String(init.body))
        Object.assign(detail, payload, {
          ownership: {
            effective: payload.data_owner_id === null ? assignment : { ...assignment, asset_id: 5 },
            conflicts: [],
          },
        })
        return Promise.resolve(new Response(JSON.stringify(detail)))
      }
      return fallback(input)
    })
    vi.stubGlobal('fetch', fetch)
    vi.mocked(getEffectiveCapabilities).mockResolvedValue({
      resource_type: 'data_asset',
      edit: true,
    })
    const wrapper = mount(DataAssetDetailPage, {
      props: { assetId: 5 },
      attachTo: document.body,
    })
    await flushPromises()
    await wrapper.get('#asset-tab-ownership').trigger('click')
    await flushPromises()
    await chooseSelectOption(wrapper, 'asset-data-owner', 'Alex Owner')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('Assigned directly to this data asset.')
    expect(wrapper.text()).toContain('Data ownership saved.')
    await chooseSelectOption(wrapper, 'asset-data-owner', 'None')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('#asset-panel-ownership').text()).toContain('Inherited from')
    const patches = fetch.mock.calls.filter(([, init]) => init?.method === 'PATCH')
    expect(patches.map(([, init]) => JSON.parse(String(init?.body)))).toEqual([
      { data_owner_id: 7 },
      { data_owner_id: null },
    ])
    wrapper.unmount()
  })

  it('shows unowned and conflicting inheritance states explicitly', async () => {
    setup(assetDetail({ ownership: { effective: null, conflicts: [] } }))
    const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
    await flushPromises()
    await wrapper.get('#asset-tab-ownership').trigger('click')
    expect(wrapper.text()).toContain('No Data Owner is assigned to this asset or its ancestors.')
    wrapper.unmount()
    setup(
      assetDetail({
        ownership: {
          effective: null,
          conflicts: [
            assignment,
            {
              ...assignment,
              asset_id: 3,
              asset_name: 'Other database',
              owner: { ...owner, id: 8, firstname: 'Other' },
            },
          ],
        },
      }),
    )
    const conflicted = mount(DataAssetDetailPage, { props: { assetId: 5 } })
    await flushPromises()
    await conflicted.get('#asset-tab-ownership').trigger('click')
    expect(conflicted.get('[role="alert"]').text()).toContain('Ownership conflict')
    expect(conflicted.get('a[href="#assets/3"]').text()).toBe('Other database')
    conflicted.unmount()
  })

  it('reports owner directory and save failures with retry support', async () => {
    const fallback = setup(assetDetail({ data_owner_id: owner.id }))
    let failDirectory = true
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
        if (String(input).startsWith('/api/users/identities?'))
          return Promise.resolve(
            new Response(JSON.stringify(failDirectory ? { detail: 'Unavailable' } : [owner]), {
              status: failDirectory ? 503 : 200,
            }),
          )
        if (init?.method === 'PATCH')
          return Promise.resolve(
            new Response(JSON.stringify({ detail: 'Data owner must be an existing user' }), {
              status: 422,
            }),
          )
        return fallback(input)
      }),
    )
    vi.mocked(getEffectiveCapabilities).mockResolvedValue({
      resource_type: 'data_asset',
      edit: true,
    })
    const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
    await flushPromises()
    await wrapper.get('#asset-tab-ownership').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Data owners could not be loaded')
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    failDirectory = false
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Data owner must be an existing user')
    wrapper.unmount()
  })
})

it('fails closed on capability errors while retaining catalogue reading', async () => {
  // Permission service failure must never grant management controls or hide readable metadata.
  setup()
  vi.mocked(getEffectiveCapabilities).mockRejectedValueOnce(new Error('Unavailable'))
  const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
  await flushPromises()
  expect(wrapper.find('.actions-trigger').exists()).toBe(false)
  expect(wrapper.text()).toContain('About this table')
  wrapper.unmount()
})

it('presents a column technical profile without guessing unavailable properties', async () => {
  // The overview distinguishes a recorded false nullability from absent technical evidence.
  setup(
    assetDetail({
      asset_type: { id: 7, code: 'column', name: 'Column' },
      attributes: {
        items: [
          ['data_type', 'LONG'],
          ['native_type', 'bigint'],
          ['nullable', false],
        ].map(([code, value], index) => ({
          attribute_type: { ...attributeType, id: index + 21, code, name: String(code) },
          value,
        })),
        missing_required_codes: [],
      },
    }),
    [],
  )
  const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
  await flushPromises()
  expect(wrapper.get('.asset-column-overview').text()).toContain('About this column')
  expect(wrapper.get('.asset-column-facts').text()).toContain('Not nullable')
  expect(wrapper.get('.asset-column-facts').text()).toContain('LONG')
  expect(wrapper.get('.asset-column-details').text()).toContain('Precision—')
  await wrapper.get('.asset-column-profile button').trigger('click')
  expect(wrapper.find('#asset-panel-properties').exists()).toBe(true)
  wrapper.unmount()
})

it('offers the existing sign-in action from the redesigned column discussion', async () => {
  // Anonymous readers receive an honest invitation without gaining comment-posting permission.
  setAnonymousVisitor(true)
  setup(
    assetDetail({
      asset_type: { id: 7, code: 'column', name: 'Column' },
      attributes: { items: [], missing_required_codes: [] },
    }),
    [],
  )
  const signIn = vi.fn(),
    stop = onSignInRequested(signIn)
  const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
  await flushPromises()
  expect(wrapper.get('.asset-column-facts').text()).toContain('Not recorded')
  await wrapper.get('.asset-column-comments button').trigger('click')
  expect(signIn).toHaveBeenCalledTimes(1)
  stop()
  wrapper.unmount()
})

it('consolidates table facts and filters loaded column names without losing links', async () => {
  // Missing measurements stay explicit while search retains navigation to the real column.
  setup(
    assetDetail({
      attributes: {
        items: [
          { attribute_type: { ...attributeType, code: 'table_type' }, value: 'EXTERNAL' },
          { attribute_type: { ...attributeType, code: 'row_count' }, value: 0 },
        ],
        missing_required_codes: [],
      },
    }),
    [relationship(), { ...relationship(summary({ id: 9, name: 'account_status' })), id: 13 }],
  )
  const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
  await flushPromises()
  expect(wrapper.get('.asset-table-facts').text()).toContain('Row count0')
  expect(wrapper.get('.asset-table-facts').text()).toContain('Columns2')
  await wrapper.get('input[type="search"]').setValue('ACCOUNT')
  expect(wrapper.findAll('.asset-table-columns tbody tr')).toHaveLength(1)
  expect(wrapper.get('.asset-table-columns tbody a').attributes('href')).toBe('#assets/9')
  await wrapper.get('input[type="search"]').setValue('nothing-matches')
  expect(wrapper.get('.asset-table-columns [role="status"]').text()).toContain('No columns match')
  await wrapper.get('input[type="search"]').setValue('')
  expect(wrapper.findAll('.asset-table-columns tbody tr')).toHaveLength(2)
  wrapper.unmount()
})

it.each(['database', 'schema'])(
  'shows accurate %s counts and filters the loaded tables',
  async (code) => {
    // View totals are independent of table rows, and filtering never changes inventory totals.
    const tables = [
      relationship(
        summary({
          id: 31,
          name: 'bank_account',
          asset_type: { id: 4, code: 'table', name: 'Table' },
        }),
      ),
      {
        ...relationship(
          summary({
            id: 32,
            name: 'mortgage_contract',
            asset_type: { id: 4, code: 'table', name: 'Table' },
          }),
        ),
        id: 13,
      },
    ]
    const fetch = setup(assetDetail({ asset_type: { id: 2, code, name: code } }), tables)
    const original = fetch.getMockImplementation()!
    fetch.mockImplementation((input) =>
      String(input).includes('target_asset_type_codes=view')
        ? Promise.resolve(
            new Response(JSON.stringify({ items: [], total: 7 }), {
              headers: { 'Content-Type': 'application/json' },
            }),
          )
        : original(input),
    )
    const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
    await flushPromises()
    expect(wrapper.get('.asset-container-facts').text().replace(/\s/g, '')).toContain(
      'Tables2Views7StatusActive',
    )
    await wrapper.get('input[type="search"]').setValue('BANK')
    expect(wrapper.findAll('[aria-label="Contained tables"] tbody tr')).toHaveLength(1)
    expect(wrapper.get('[aria-label="Contained tables"] a').attributes('href')).toBe('#assets/31')
    expect(wrapper.get('.asset-container-facts').text()).toContain('Tables2')
    await wrapper.get('input[type="search"]').setValue('no-match')
    expect(
      wrapper.get('[aria-labelledby="asset-contents-heading"] [role="status"]').text(),
    ).toContain('No tables match')
    await wrapper.get('input[type="search"]').setValue('')
    expect(wrapper.findAll('[aria-label="Contained tables"] tbody tr')).toHaveLength(2)
    wrapper.unmount()
  },
)

it('distinguishes a failed View count from zero and retries without blocking tables', async () => {
  // A summary failure does not hide usable table inventory or claim no Views exist.
  const fetch = setup(assetDetail({ asset_type: { id: 2, code: 'schema', name: 'Schema' } }), [])
  const original = fetch.getMockImplementation()!
  let fail = true
  fetch.mockImplementation((input) =>
    String(input).includes('target_asset_type_codes=view') && fail
      ? Promise.resolve(new Response('{}', { status: 503 }))
      : original(input),
  )
  const wrapper = mount(DataAssetDetailPage, { props: { assetId: 5 } })
  await flushPromises()
  expect(wrapper.get('.asset-container-facts').text()).toContain('ViewsUnavailable')
  expect(wrapper.text()).toContain('No tables are linked to this schema.')
  fail = false
  await wrapper.get('.asset-container-facts button').trigger('click')
  await flushPromises()
  expect(wrapper.get('.asset-container-facts').text()).toContain('Views0')
  wrapper.unmount()
})
