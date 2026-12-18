import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import DataProductsOverview from './DataProductsOverview.vue'
import {
  queryDataProducts,
  deleteDataProduct,
  type DataProductDiscoveryItem,
  type DataProductDiscoveryPage,
} from '../../services/dataProducts'
import { getEffectiveCapabilitiesForResources } from '../../services/authorization'
import {
  getProductPublicationDetail,
  type ProductPublicationDetail,
} from '../../services/dataProductPublications'
import { confirmAction } from '../../composables/useActionConfirmation'
import { chooseSelectOption } from '../../testUtils'
import { listDomains } from '../../services/domains'
vi.mock('../../services/domains', () => ({ listDomains: vi.fn() }))
vi.mock('../../services/dataProducts', async (original) => ({
  ...(await original<typeof import('../../services/dataProducts')>()),
  queryDataProducts: vi.fn(),
  deleteDataProduct: vi.fn(),
}))
vi.mock('../../services/dataProductPublications', async (original) => ({
  ...(await original<typeof import('../../services/dataProductPublications')>()),
  getProductPublicationDetail: vi.fn(),
}))
vi.mock('../../composables/useActionConfirmation', () => ({ confirmAction: vi.fn() }))
vi.mock('./DataProductYamlDialog.vue', () => ({
  default: {
    props: ['product'],
    template: '<div role="dialog">Declaration for {{ product.name }}</div>',
  },
}))
enableAutoUnmount(afterEach)
const currentUser = {
  id: 1,
  username: 'alice',
  firstname: 'Alice',
  lastname: 'Example',
  email: 'alice@example.test',
  is_disabled: false,
  roles_and_responsibilities: [],
  role: 'admin' as const,
}
const product: DataProductDiscoveryItem = {
  id: 30,
  family_id: 30,
  major_version: 1,
  environment: 'catalog',
  publication_method: 'steward_ui',
  creation_method_known: true,
  current_published_version: '1.2.3',
  name: 'Customer 360',
  definition: 'Trusted customer data.',
  type: 'subject-oriented',
  status: 'published',
  update_frequency: 'daily',
  data_product_owner_id: 1,
  domain_id: 10,
  certification_status: true,
  ownership_acknowledged: true,
  icon: 'database',
  last_updated: '2026-10-13T10:00:00',
  domain_name: 'Finance',
  owner_name: 'Alice Example',
  classification_code: 'CONFIDENTIAL',
  asset_count: 2,
  can_edit: true,
  can_delete: false,
  can_create_major: true,
  can_view_declaration: true,
  declaration_available: true,
  data_quality: {
    score: '88.25',
    rag_status: 'amber',
    total_assets: 2,
    assessed_assets: 1,
    unassessed_assets: 1,
    asset_coverage: '50.00',
    coverage: '96.00',
    total_checks: 8,
    passed_checks: 6,
    warned_checks: 1,
    failed_checks: 1,
    error_checks: 0,
    last_assessed_at: '2026-10-27T08:00:00Z',
  },
}
function result(items = [product], total = 41): DataProductDiscoveryPage {
  // Off-page counts expose accidental aggregation of only the visible rows.
  return {
    items,
    total,
    catalogue_total: 41,
    family_count: 35,
    pagination_total: total,
    pagination_unit: 'entries',
    summary: { entries: total, published: 30, steward_created: 23, programmatic_created: 18 },
    facets: {
      domains: [{ id: 10, name: 'Finance', count: 41 }],
      statuses: { published: 30 },
      types: { 'subject-oriented': 41 },
      certifications: { true: 30, false: 11 },
    },
    quality_counts: { green: 8, amber: 4, red: 2, unknown: 27 },
  }
}
beforeEach(() => {
  // Each scenario has independent browser state and transport decisions.
  window.history.replaceState(null, '', '#products')
  sessionStorage.clear()
  localStorage.removeItem('marketplace.products.columns')
  vi.mocked(queryDataProducts).mockReset().mockResolvedValue(result())
  vi.mocked(listDomains)
    .mockReset()
    .mockResolvedValue([
      { id: 10, name: 'Finance', description: '', functional_owner_id: 1, icon: null },
    ])
  vi.mocked(deleteDataProduct).mockReset().mockResolvedValue(undefined)
  vi.mocked(confirmAction).mockResolvedValue(true)
  vi.mocked(getProductPublicationDetail)
    .mockReset()
    .mockResolvedValue({} as ProductPublicationDetail)
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})
it('highlights broken compatibility without replacing Published or changing Data Quality', async () => {
  // Scan breakage is an extra assurance state even when measured Data Quality remains healthy.
  vi.mocked(queryDataProducts).mockResolvedValue(
    result([{ ...product, compatibility_status: 'broken' }]),
  )
  const wrapper = mount(DataProductsOverview, { props: { currentUser } })
  await flushPromises()
  const row = wrapper.get('[data-product-id="30"]')
  expect(row.classes()).toContain('product-compatibility-row')
  expect(row.find('.product-compatibility-badge').text()).toBe('Broken compatibility')
  expect(row.find('.marketplace-status-badge--success').text()).toBe('Published')
  expect(row.text()).toContain('88.25%')
  expect(row.text()).toContain('Schema issues detected')
})
it('uses the shared landing-page banner, breadcrumb and leading product icon', async () => {
  const wrapper = mount(DataProductsOverview, { props: { currentUser } })
  await flushPromises()
  const hero = wrapper.get('.data-products-hero.entity-hero--bleed')
  expect(hero.attributes('data-hero-family')).toBe('product')
  expect(hero.find('.container.page-header--hero.page-header--browse').exists()).toBe(true)
  expect(hero.get('.app-breadcrumb--overlay').attributes('data-breadcrumb-placement')).toBe(
    'integrated',
  )
  const header = wrapper.getComponent({ name: 'MarketplacePageHeader' })
  expect(header.props()).toMatchObject({
    heroFamily: 'product',
    embedded: true,
    variant: 'banner',
  })
  expect(
    header
      .get('.marketplace-page-header__leading .entity-hero-icon')
      .attributes('data-entity-type'),
  ).toBe('data_product')
  expect(hero.findAll('h1')).toHaveLength(1)
  expect(hero.find('.catalog-summary').exists()).toBe(true)
  expect(header.find('button.create-button').exists()).toBe(true)
})
it('uses coherent off-page counts and authoritative metadata without per-row context requests', async () => {
  const wrapper = mount(DataProductsOverview, { props: { currentUser } })
  await flushPromises()
  expect(wrapper.get('.catalog-summary').text()).toContain('41Data products')
  expect(wrapper.get('.catalog-summary').text()).toContain('23Steward-created')
  expect(wrapper.get('.catalog-toolbar').text()).toContain('41 entries across 35 product families')
  expect(wrapper.get('tbody').text()).toContain('v1.2.3')
  expect(wrapper.get('tbody').text()).toContain('Steward-published')
  expect(wrapper.find('[data-classification="CONFIDENTIAL"]').exists()).toBe(true)
  expect(wrapper.get('.catalog-cell-quality').text()).toContain('1 / 2 assets assessed')
  expect(wrapper.get('.catalog-quality').attributes('aria-label')).toContain('Needs attention')
  expect(getEffectiveCapabilitiesForResources).not.toHaveBeenCalled()
  expect(getProductPublicationDetail).not.toHaveBeenCalled()
  // Publication-method filtering keeps the same visual identity as Data Products.
  expect(wrapper.find('#data-products-method-trigger .lucide-package').exists()).toBe(true)
})
it.each([
  ['domain', '10', 'domainIds'],
  ['status', 'published', 'statuses'],
  ['method', 'programmatic', 'publicationMethods'],
  ['quality', 'amber', 'qualityStatuses'],
  ['type', 'subject-oriented', 'types'],
  ['certification', 'true', 'certifications'],
  ['classification', 'CONFIDENTIAL', 'classifications'],
])('applies the %s filter before pagination', async (key, value, field) => {
  const wrapper = mount(DataProductsOverview, { props: { currentUser } })
  await flushPromises()
  await wrapper.get('nav[aria-label="Data product pages"] button:last-child').trigger('click')
  await flushPromises()
  if (['type', 'certification', 'classification'].includes(key))
    await wrapper.get('.marketplace-filter-bar__additional summary').trigger('click')
  await wrapper.get(`#data-products-${key}-trigger`).trigger('click')
  await flushPromises()
  const panel = document.querySelector(`#data-products-${key}-panel`)!
  panel.querySelector<HTMLInputElement>(`input[value="${value}"]`)!.click()
  panel.querySelector<HTMLButtonElement>('.button')!.click()
  await flushPromises()
  expect(queryDataProducts).toHaveBeenLastCalledWith(
    expect.objectContaining({ [field]: [value], offset: 0 }),
  )
})
it('aggregates disjoint domain counts and persists a complete hierarchy through Apply and remount', async () => {
  vi.mocked(listDomains).mockResolvedValue([
    { id: 10, name: 'Finance', description: '', functional_owner_id: 1, icon: null },
    {
      id: 11,
      name: 'Belgium',
      description: '',
      functional_owner_id: 1,
      icon: null,
      parent_domain_id: 10,
    },
    {
      id: 12,
      name: 'Czechia',
      description: '',
      functional_owner_id: 1,
      icon: null,
      parent_domain_id: 10,
    },
  ])
  const page = result()
  page.facets.domains = [
    { id: 10, name: 'Finance', count: 2 },
    { id: 11, name: 'Belgium', count: 4 },
    { id: 12, name: 'Czechia', count: 6 },
  ]
  vi.mocked(queryDataProducts).mockResolvedValue(page)
  window.history.replaceState(null, '', '#products?domain=11&domain=12&status=published')
  const wrapper = mount(DataProductsOverview)
  await flushPromises()
  expect(queryDataProducts).toHaveBeenLastCalledWith(
    expect.objectContaining({ domainIds: ['11', '12'], statuses: ['published'] }),
  )
  await wrapper.get('#data-products-domain-trigger').trigger('click')
  await flushPromises()
  const parent = document.querySelector<HTMLInputElement>(
    '#data-products-domain-panel input[value="10"]',
  )!
  expect(parent.checked).toBe(true)
  expect(parent.closest('li')!.querySelector('.filter-tree__count')!.textContent).toBe('12')
  expect(document.querySelector('#data-products-domain-panel input[value="11"]')).toBeNull()
  document
    .querySelector<HTMLButtonElement>(
      '#data-products-domain-panel .filter-dropdown__footer .button',
    )!
    .click()
  await flushPromises()
  expect(queryDataProducts).toHaveBeenLastCalledWith(
    expect.objectContaining({ domainIds: ['10', '11', '12'], statuses: ['published'], offset: 0 }),
  )
  expect(new URLSearchParams(location.hash.split('?')[1]).getAll('domain')).toEqual([
    '10',
    '11',
    '12',
  ])
  expect(sessionStorage.getItem('marketplace.view-return:anonymous:products')).toContain(
    'domain=10&domain=11&domain=12',
  )
  expect(listDomains).toHaveBeenCalledTimes(1)
  wrapper.unmount()
  mount(DataProductsOverview)
  await flushPromises()
  expect(queryDataProducts).toHaveBeenLastCalledWith(
    expect.objectContaining({ domainIds: ['10', '11', '12'], statuses: ['published'] }),
  )
})

it('surfaces hierarchy loading errors and retries without silently replacing the tree with a flat list', async () => {
  vi.mocked(listDomains).mockRejectedValueOnce(new Error('Domain hierarchy unavailable.'))
  const wrapper = mount(DataProductsOverview)
  await flushPromises()
  expect(wrapper.text()).toContain('Data products could not be loaded. Please try again.')
  expect(wrapper.get('#data-products-domain-trigger').attributes('disabled')).toBeDefined()
  await wrapper.get('.retry-notice button').trigger('click')
  await flushPromises()
  expect(wrapper.find('.retry-notice').exists()).toBe(false)
  expect(wrapper.get('#data-products-domain-trigger').attributes('disabled')).toBeUndefined()
  expect(listDomains).toHaveBeenCalledTimes(2)
})
it('restores URL scope and keeps presentation preferences when clearing criteria', async () => {
  window.history.replaceState(
    null,
    '',
    '#products?mine=true&method=programmatic&version=latest_published&grouped=true&page=2&sort=updated',
  )
  const wrapper = mount(DataProductsOverview, { props: { currentUser } })
  await flushPromises()
  expect(queryDataProducts).toHaveBeenLastCalledWith(
    expect.objectContaining({
      mine: true,
      publicationMethods: ['programmatic'],
      versionScope: 'latest_published',
      grouped: true,
      offset: 20,
      sort: 'updated',
    }),
  )
  await wrapper.get('.marketplace-filter-bar__clear-all').trigger('click')
  await flushPromises()
  expect(queryDataProducts).toHaveBeenLastCalledWith(
    expect.objectContaining({ mine: false, publicationMethods: [], grouped: true, offset: 0 }),
  )
})
it('changes scope and sort through shared accessible selects', async () => {
  const wrapper = mount(DataProductsOverview)
  await flushPromises()
  await chooseSelectOption(wrapper, 'catalog-version-scope', 'Latest published major only')
  await chooseSelectOption(wrapper, 'data-products-sort', 'Quality (highest first)')
  expect(queryDataProducts).toHaveBeenLastCalledWith(
    expect.objectContaining({ versionScope: 'latest_published', sort: 'quality-high', offset: 0 }),
  )
  expect(window.location.hash).toContain('version=latest_published')
})
it('paginates server families and expands without additional requests', async () => {
  vi.mocked(queryDataProducts).mockResolvedValue({
    ...result(
      [product, { ...product, id: 31, major_version: 2, current_published_version: '2.0.0' }],
      2,
    ),
    groups: [{ family_id: 30, environment: 'catalog', label: 'Customer 360', matching_entries: 2 }],
    family_count: 1,
    pagination_total: 1,
    pagination_unit: 'families',
  })
  window.history.replaceState(null, '', '#products?grouped=true')
  const wrapper = mount(DataProductsOverview)
  await flushPromises()
  expect(wrapper.findAll('tbody tr')).toHaveLength(3)
  expect(wrapper.get('.metadata-pagination').text()).toContain('Showing 1–1 of 1 family')
  await wrapper.get('.catalog-family button').trigger('click')
  expect(wrapper.findAll('[data-product-id]')).toHaveLength(0)
  expect(queryDataProducts).toHaveBeenCalledTimes(1)
})
it('persists actual column choices while retaining identity', async () => {
  const wrapper = mount(DataProductsOverview)
  await flushPromises()
  await wrapper.get('input[value="type"]').setValue(true)
  await wrapper.get('input[value="publication"]').setValue(false)
  expect(wrapper.get('thead').text()).toContain('Product type')
  expect(wrapper.find('.catalog-cell-publication').exists()).toBe(false)
  expect(wrapper.get('.catalog-product-title a').text()).toBe('Customer 360')
  expect(localStorage.getItem('marketplace.products.columns')).toContain('type')
})
it('does not fabricate a published version or declaration for a proposed successor', async () => {
  vi.mocked(queryDataProducts).mockResolvedValue(
    result([
      {
        ...product,
        status: 'build',
        current_published_version: null,
        proposed_version: '2.0.0',
        can_view_declaration: false,
      },
    ]),
  )
  const wrapper = mount(DataProductsOverview)
  await flushPromises()
  expect(wrapper.find('.catalog-version').exists()).toBe(false)
  expect(wrapper.get('.catalog-meta').text()).toContain('Proposed v2.0.0')
  expect(wrapper.get('.catalog-contract').attributes('disabled')).toBeDefined()
  expect(wrapper.get('.catalog-contract-explanation').attributes('tabindex')).toBe('0')
  expect(wrapper.get('#contract-help-30').text()).toContain('formal ODPS declaration')
})
it('keeps retired history accessible and unavailable declarations truthful', async () => {
  vi.mocked(queryDataProducts).mockResolvedValue(
    result([{ ...product, status: 'retired', declaration_available: false }]),
  )
  const wrapper = mount(DataProductsOverview)
  await flushPromises()
  expect(wrapper.get('.catalog-contract').text()).toBe('Unavailable')
  await wrapper.get('.catalog-contract').trigger('click')
  await flushPromises()
  expect(getProductPublicationDetail).toHaveBeenCalledExactlyOnceWith(30)
  expect(wrapper.get('[role="dialog"]').text()).toContain('Customer 360')
})
it('discards late declaration context after switching products and prevents duplicate selection', async () => {
  let finish!: (value: ProductPublicationDetail) => void
  vi.mocked(getProductPublicationDetail).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve
      }),
  )
  vi.mocked(queryDataProducts).mockResolvedValue(
    result([product, { ...product, id: 31, name: 'Risk portfolio' }]),
  )
  const wrapper = mount(DataProductsOverview)
  await flushPromises()
  await wrapper.get('[data-product-id="30"] .catalog-contract').trigger('click')
  expect(
    wrapper.get('[data-product-id="30"] .catalog-contract').attributes('disabled'),
  ).toBeDefined()
  await wrapper.get('[data-product-id="31"] .catalog-contract').trigger('click')
  await flushPromises()
  finish({} as ProductPublicationDetail)
  await flushPromises()
  expect(wrapper.get('[role="dialog"]').text()).toBe('Declaration for Risk portfolio')
})
it('offers per-contract retry without discarding the list', async () => {
  vi.mocked(getProductPublicationDetail).mockRejectedValueOnce(
    new Error('Access temporarily unavailable'),
  )
  const wrapper = mount(DataProductsOverview)
  await flushPromises()
  await wrapper.get('.catalog-contract').trigger('click')
  await flushPromises()
  expect(wrapper.get('.catalog-contract-error').text()).toContain('Access temporarily unavailable')
  await wrapper.get('.catalog-contract-error button').trigger('click')
  await flushPromises()
  expect(wrapper.get('[role="dialog"]').text()).toContain('Customer 360')
  expect(queryDataProducts).toHaveBeenCalledTimes(1)
})
it('debounces and cancels search and discards stale responses', async () => {
  vi.useFakeTimers()
  let finish!: (value: DataProductDiscoveryPage) => void
  vi.mocked(queryDataProducts).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve
      }),
  )
  const wrapper = mount(DataProductsOverview)
  const signal = vi.mocked(queryDataProducts).mock.calls[0][0]?.signal
  await wrapper.get('#data-products-search').setValue('Ledger')
  expect(signal?.aborted).toBe(true)
  await vi.advanceTimersByTimeAsync(250)
  await flushPromises()
  finish(result([{ ...product, name: 'Stale' }]))
  await flushPromises()
  expect(wrapper.get('tbody').text()).not.toContain('Stale')
})
it('handles retryable API failure and filtered empty results', async () => {
  vi.mocked(queryDataProducts)
    .mockRejectedValueOnce(new Error('Unavailable'))
    .mockResolvedValue(result([], 0))
  const wrapper = mount(DataProductsOverview)
  await flushPromises()
  expect(wrapper.get('[role="alert"]').text()).toContain('could not be loaded')
  await wrapper.get('.retry-notice button').trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('No data products match your filters')
})
it('keeps confirmed deletion for unpublished entries and hides it after publication', async () => {
  const wrapper = mount(DataProductsOverview, { props: { currentUser } })
  await flushPromises()
  await wrapper.get('[aria-label="Actions for Customer 360"]').trigger('click')
  expect(wrapper.text()).not.toContain('Delete data product')
  wrapper.unmount()
  vi.mocked(queryDataProducts).mockResolvedValue(
    result([
      {
        ...product,
        status: 'design',
        current_published_version: null,
        can_delete: true,
        can_create_major: false,
      },
    ]),
  )
  vi.mocked(confirmAction).mockResolvedValue(false)
  const draft = mount(DataProductsOverview, { props: { currentUser } })
  await flushPromises()
  await draft.get('[aria-label="Actions for Customer 360"]').trigger('click')
  await draft.get('[role="menuitem"]:last-child').trigger('click')
  expect(deleteDataProduct).not.toHaveBeenCalled()
})
it('preserves Ask AI and restores keyboard focus on Escape', async () => {
  const wrapper = mount(DataProductsOverview, { props: { currentUser }, attachTo: document.body })
  await flushPromises()
  const button = wrapper.get('button[aria-label="Ask AI to find a data product"]')
  await button.trigger('click')
  await flushPromises()
  expect(wrapper.get('[role="dialog"]').attributes('aria-modal')).toBe('false')
  expect(wrapper.find('.agent-page--compact').exists()).toBe(true)
  window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
  await flushPromises()
  expect(document.activeElement).toBe(button.element)
})

it('never describes a Published entry with missing release evidence as unpublished', async () => {
  // A legacy publication without a release pointer needs an honest unavailable state.
  vi.mocked(queryDataProducts).mockResolvedValue(
    result([{ ...product, current_published_version: null, declaration_available: false }]),
  )
  const wrapper = mount(DataProductsOverview)
  await flushPromises()
  expect(wrapper.get('.catalog-contract').text()).toBe('Unavailable')
  expect(wrapper.get('.catalog-meta').text()).toContain('Published version unavailable')
  expect(wrapper.get('.catalog-meta').text()).not.toContain('Not yet published')
})

it('announces initial product loading once before showing the catalogue count', async () => {
  // Result rows own the pending-read message; toolbar counts wait for the first complete response.
  let finish!: (value: DataProductDiscoveryPage) => void
  vi.mocked(queryDataProducts).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve
      }),
  )
  const wrapper = mount(DataProductsOverview)
  await flushPromises()
  expect(wrapper.findAll('[role="status"]').map((status) => status.text())).toEqual([
    'Loading data products...',
  ])
  expect(wrapper.get('.catalog-toolbar').text()).not.toContain('Catalog unavailable')
  finish(result())
  await flushPromises()
  expect(wrapper.find('.marketplace-loading-rows').exists()).toBe(false)
  expect(wrapper.get('.catalog-toolbar').text()).toContain('41 entries')
})

it('keeps unavailable feedback but announces only the result loader when retrying', async () => {
  // Retrying a failed first read must not add a second toolbar loading announcement.
  vi.mocked(queryDataProducts).mockRejectedValueOnce(new Error('Products unavailable'))
  const wrapper = mount(DataProductsOverview)
  await flushPromises()
  expect(wrapper.get('.catalog-toolbar').text()).toContain('Catalog unavailable')
  let finish!: (value: DataProductDiscoveryPage) => void
  vi.mocked(queryDataProducts).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve
      }),
  )
  await wrapper.get('.retry-notice button').trigger('click')
  await flushPromises()
  expect(wrapper.findAll('[role="status"]').map((status) => status.text())).toEqual([
    'Loading data products...',
  ])
  finish(result())
  await flushPromises()
  expect(wrapper.find('.retry-notice').exists()).toBe(false)
})

it('retains the last complete table while grouping is being refreshed', async () => {
  // Grouping is applied with its server response, avoiding an empty table during network latency.
  const wrapper = mount(DataProductsOverview)
  await flushPromises()
  let finish!: (value: DataProductDiscoveryPage) => void
  vi.mocked(queryDataProducts).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve
      }),
  )
  await wrapper.get('[role="switch"]').trigger('click')
  expect(wrapper.findAll('[data-product-id]')).toHaveLength(1)
  expect(wrapper.find('.marketplace-loading-rows').exists()).toBe(false)
  finish({
    ...result(),
    groups: [
      { family_id: 30, environment: 'catalog', label: 'Customer family', matching_entries: 1 },
    ],
    pagination_unit: 'families',
    pagination_total: 35,
  })
  await flushPromises()
  expect(wrapper.findAll('[data-product-id]')).toHaveLength(1)
  expect(wrapper.get('.catalog-family').text()).toContain('Customer family')
})

it('retains accessible full descriptions behind the compact row preview', async () => {
  // Long definitions still expand in place without changing a product's route or actions.
  const definition = 'Governed customer information supporting business analytics. '.repeat(8)
  vi.mocked(queryDataProducts).mockResolvedValue(result([{ ...product, definition }]))
  const wrapper = mount(DataProductsOverview)
  await flushPromises()
  const preview = wrapper.get('tbody .description-preview')
  expect(preview.get('summary').text()).toContain('Read full description')
  ;(preview.element as HTMLDetailsElement).open = true
  await preview.trigger('toggle')
  expect(preview.get('.description-preview__full').text()).toBe(definition.trim())
  expect(wrapper.get('.data-product-detail-link').attributes('href')).toBe('#products/30')
})
