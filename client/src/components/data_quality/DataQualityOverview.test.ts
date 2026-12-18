import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DataQualityOverview from './DataQualityOverview.vue'
import { setAnonymousVisitor } from '../../services/accessState'
import { chooseDomainOptions, chooseSelectOption, flushAsyncViews } from '../../testUtils'

const mocks = vi.hoisted(() => ({
  getDataQualityOverview: vi.fn(),
  getDataQualityTrend: vi.fn(),
  listAssetTypes: vi.fn(),
  listDomains: vi.fn(),
  listSourceSystems: vi.fn(),
  listPublicExplorerSources: vi.fn(),
}))

vi.mock('../../services/dataQuality', () => ({
  getDataQualityOverview: mocks.getDataQualityOverview,
  getDataQualityTrend: mocks.getDataQualityTrend,
}))
vi.mock('../../services/assets', () => ({ listAssetTypes: mocks.listAssetTypes }))
vi.mock('../../services/domains', () => ({ listDomains: mocks.listDomains }))
vi.mock('../../services/sourceSystems', () => ({
  listSourceSystems: mocks.listSourceSystems,
  listPublicExplorerSources: mocks.listPublicExplorerSources,
}))

const summary = {
  total_assets: 2,
  monitored_assets: 1,
  assessed_assets: 1,
  unassessed_assets: 1,
  total_active_checks: 2,
  green_assets: 0,
  amber_assets: 0,
  red_assets: 1,
  unknown_assets: 1,
  average_score: '63.50',
  average_coverage: '50.00',
}
const assessedItem = {
  asset: {
    id: 21,
    name: 'Orders',
    asset_type_id: 3,
    asset_type_name: 'Table',
    source_system_id: 4,
    source_system_name: 'Warehouse',
    data_domain_id: 8,
    data_domain_name: 'Customer',
  },
  asset_record: {
    id: 21,
    asset_type_id: 3,
    name: 'orders',
    display_name: 'Orders',
    description: 'Order records',
    status: 'active',
    origin: 'discovered',
    source_system_id: 4,
    external_id: 'orders',
    external_qualified_name: 'warehouse.orders',
    external_url: null,
    metadata_json: null,
    created_at: '2026-01-01T00:00:00',
    updated_at: '2026-01-01T00:00:00',
    first_discovered_at: null,
    last_seen_at: null,
    metadata_updated_at: null,
  },
  score: '63.50',
  rag_status: 'red',
  coverage: '50.00',
  assessed_at: '2026-01-01T12:00:00',
  total_checks: 2,
  active_checks: 2,
  evaluated_checks: 1,
  passed_checks: 0,
  warned_checks: 0,
  failed_checks: 1,
  error_checks: 0,
  last_execution_at: '2026-01-01T12:00:00',
}
const unassessedItem = {
  ...assessedItem,
  asset: {
    ...assessedItem.asset,
    id: 22,
    name: 'Contacts',
    source_system_id: null,
    source_system_name: null,
    data_domain_id: null,
    data_domain_name: null,
  },
  asset_record: {
    ...assessedItem.asset_record,
    id: 22,
    name: 'contacts',
    external_qualified_name: null,
  },
  score: '75.00',
  rag_status: 'unknown',
  coverage: '25.00',
  assessed_at: '2026-01-01T12:00:00',
  active_checks: 0,
  evaluated_checks: 0,
  passed_checks: 0,
  warned_checks: 0,
  failed_checks: 0,
  error_checks: 0,
  last_execution_at: null,
}

function overview(items = [assessedItem, unassessedItem]) {
  return { items, total: 26, offset: 0, limit: 25, summary }
}

describe('Data Quality overview', () => {
  beforeEach(() => {
    setAnonymousVisitor(false)
    window.location.hash = '#data-quality'
    mocks.getDataQualityOverview.mockReset().mockResolvedValue(overview())
    mocks.getDataQualityTrend.mockReset().mockResolvedValue({
      points: [
        {
          date: '2026-01-01',
          average_score: '61.00',
          assessed_assets: 1,
          total_assets: 2,
          coverage: '50.00',
        },
        {
          date: '2026-01-02',
          average_score: '63.50',
          assessed_assets: 1,
          total_assets: 2,
          coverage: '50.00',
        },
      ],
    })
    mocks.listAssetTypes.mockResolvedValue({
      items: [
        {
          id: 3,
          code: 'table',
          name: 'Table',
          asset_count: 2,
          is_active: true,
        },
      ],
      total: 1,
    })
    mocks.listDomains.mockResolvedValue([{ id: 8, name: 'Customer' }])
    mocks.listSourceSystems.mockResolvedValue({
      items: [{ id: 4, name: 'Warehouse' }],
      total: 1,
    })
    mocks.listPublicExplorerSources.mockReset().mockResolvedValue({
      items: [{ id: 4, name: 'Warehouse' }],
      total: 1,
    })
  })

  afterEach(() => setAnonymousVisitor(false))

  it('loads public source identities and quality without requesting connector configuration', async () => {
    setAnonymousVisitor(true)
    mocks.listSourceSystems.mockClear()
    const wrapper = mount(DataQualityOverview)
    await flushPromises()
    expect(mocks.listPublicExplorerSources).toHaveBeenCalledWith(0, 100, expect.any(AbortSignal))
    expect(mocks.listSourceSystems).not.toHaveBeenCalled()
    expect(wrapper.get('#quality-source-filter').text()).toContain('Warehouse')
    expect(wrapper.get('.data-quality__table').text()).toContain('63.5%')
    wrapper.unmount()
  })

  it('shows backend KPIs, RAG, check counts, coverage, trend, and unassessed Assets', async () => {
    const wrapper = mount(DataQualityOverview)
    await flushPromises()

    expect(wrapper.text()).toContain('Assets monitored')
    expect(wrapper.text()).toContain('Needs attention')
    expect(wrapper.text()).toContain('Not assessed')
    expect(wrapper.text()).toContain('1 / 2')
    expect(wrapper.text()).toContain('50.00%')
    expect(wrapper.get('.data-quality__trend-heading').text()).toContain('+2.50 pp')
    expect(wrapper.get('a[href="#assets/21?tab=data-quality"]').text()).toContain('Orders')
    expect(wrapper.get('a[href="#domains/8"]').text()).toContain('Customer')
    expect(wrapper.get('a[href="#assets/22?tab=data-quality"]').text()).toContain('Contacts')
    expect(wrapper.find('.data-quality__sparkline').exists()).toBe(true)
    expect(wrapper.get('table').text()).toContain('Not assessed')
    expect(mocks.getDataQualityOverview).toHaveBeenCalledWith(
      expect.objectContaining({ limit: 25, sortBy: 'name', offset: 0 }),
    )
    wrapper.unmount()
  })

  it.each([false, true])('disables unavailable Domain choices (load failure: %s)', async (fail) => {
    // Empty or unavailable catalogues must not offer a misleading Domain selection.
    if (fail) mocks.listDomains.mockRejectedValue(new Error('Unavailable'))
    else mocks.listDomains.mockResolvedValue([])
    const wrapper = mount(DataQualityOverview)
    expect(wrapper.get('#quality-domain-filter-trigger').attributes('disabled')).toBeDefined()
    await flushPromises()
    expect(wrapper.get('#quality-domain-filter-trigger').attributes('disabled')).toBeDefined()
    if (fail) expect(wrapper.text()).toContain('Filter options could not be loaded.')
    wrapper.unmount()
  })

  it('groups subdomains and preserves exact scope for inventory and trend requests', async () => {
    // Grouping provides context without treating a parent choice as a selection of its children.
    mocks.listDomains.mockResolvedValue([
      { id: 8, name: 'Customer', parent_domain_id: 7 },
      { id: 7, name: 'Commercial', parent_domain_id: null },
      { id: 9, name: 'Retail', parent_domain_id: 8 },
    ])
    const wrapper = mount(DataQualityOverview, { attachTo: document.body })
    await flushPromises()
    await wrapper.get('#quality-domain-filter-trigger').trigger('click')
    await flushAsyncViews()
    const panel = document.getElementById('quality-domain-filter-panel')!
    expect(panel.textContent).toContain('Commercial')
    expect(panel.textContent).not.toContain('Retail')
    panel.querySelector<HTMLButtonElement>('[aria-label="Expand Commercial"]')!.click()
    await flushPromises()
    expect(panel.textContent).toContain('Customer')
    expect(panel.textContent).not.toContain('Retail')
    // Searching a nested Domain retains its ancestor path and selects just that Domain.
    const search = panel.querySelector<HTMLInputElement>('input[type="search"]')!
    search.value = 'Retail'
    search.dispatchEvent(new Event('input', { bubbles: true }))
    await flushPromises()
    expect(panel.textContent).toContain('Commercial')
    expect(panel.textContent).toContain('Customer')
    const retail = [...panel.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')].find(
      (input) => [...(input.labels ?? [])].some((label) => label.textContent?.includes('Retail')),
    )!
    retail.click()
    await flushPromises()
    expect(wrapper.get('#quality-domain-filter-trigger').text()).toContain('Selected domains')
    expect(mocks.getDataQualityOverview).toHaveBeenLastCalledWith(
      expect.objectContaining({ dataDomainId: 9, offset: 0 }),
    )
    expect(mocks.getDataQualityTrend).toHaveBeenLastCalledWith(
      expect.objectContaining({ dataDomainId: 9 }),
    )
    await chooseSelectOption(wrapper, 'quality-domain-filter', 'Commercial')
    expect(mocks.getDataQualityOverview).toHaveBeenLastCalledWith(
      expect.objectContaining({ dataDomainId: 7 }),
    )
    await chooseDomainOptions(wrapper, 'quality-domain-filter', ['Commercial', 'Retail'])
    expect(mocks.getDataQualityOverview).toHaveBeenLastCalledWith(
      expect.objectContaining({ dataDomainId: undefined, dataDomainIds: [7, 9], offset: 0 }),
    )
    expect(mocks.getDataQualityTrend).toHaveBeenLastCalledWith(
      expect.objectContaining({ dataDomainIds: [7, 9] }),
    )
    await chooseSelectOption(wrapper, 'quality-domain-filter', 'All domains')
    expect(mocks.getDataQualityOverview).toHaveBeenLastCalledWith(
      expect.objectContaining({ dataDomainId: undefined }),
    )
    wrapper.unmount()
  })

  it('combines filters, server sorting, and pagination requests', async () => {
    const wrapper = mount(DataQualityOverview)
    await flushPromises()

    await chooseSelectOption(wrapper, 'quality-domain-filter', 'Customer')
    await flushPromises()
    await wrapper.get('#quality-type-filter').setValue('3')
    await flushPromises()
    await wrapper.get('#quality-source-filter').setValue('4')
    await flushPromises()
    await wrapper.get('#quality-status-filter').setValue('red')
    await flushPromises()
    expect(mocks.getDataQualityOverview).toHaveBeenLastCalledWith(
      expect.objectContaining({
        dataDomainId: 8,
        assetTypeId: 3,
        sourceSystemId: 4,
        ragStatus: 'red',
      }),
    )

    await wrapper.get('th:nth-child(5) button').trigger('click')
    await flushPromises()
    expect(mocks.getDataQualityOverview).toHaveBeenLastCalledWith(
      expect.objectContaining({ sortBy: 'score', sortDirection: 'desc' }),
    )

    await wrapper.get('.data-quality__pagination button:last-child').trigger('click')
    await flushPromises()
    expect(mocks.getDataQualityOverview).toHaveBeenLastCalledWith(
      expect.objectContaining({ offset: 25 }),
    )
    wrapper.unmount()
  })

  it('clears sidebar filters while preserving bookmarked search and sorting for inventory and trend', async () => {
    // Readers keep their table context when widening the filter scope.
    window.history.replaceState(
      null,
      '',
      '#data-quality?q=Orders&sort=score&direction=desc&quality=red&domain=8&type=3&source=4&monitored=true&offset=25',
    )
    const wrapper = mount(DataQualityOverview)
    await flushPromises()
    await wrapper.get('.marketplace-filter-panel__heading button').trigger('click')
    await flushPromises()
    const retained = {
      search: 'Orders',
      sortBy: 'score',
      sortDirection: 'desc',
      offset: 0,
      assetTypeId: undefined,
      sourceSystemId: undefined,
      dataDomainId: undefined,
      ragStatus: undefined,
      monitoredOnly: undefined,
    }
    expect(mocks.getDataQualityOverview).toHaveBeenLastCalledWith(expect.objectContaining(retained))
    expect(mocks.getDataQualityTrend).toHaveBeenLastCalledWith(
      expect.objectContaining({ search: 'Orders', dataDomainId: undefined }),
    )
    expect(wrapper.get<HTMLInputElement>('#data-quality-search').element.value).toBe('Orders')
    expect(wrapper.get('th:nth-child(5)').attributes('aria-sort')).toBe('descending')
    const params = new URLSearchParams(window.location.hash.split('?')[1])
    expect(params.get('q')).toBe('Orders')
    expect(params.get('sort')).toBe('score')
    expect(params.get('direction')).toBe('desc')
    expect(params.has('quality')).toBe(false)
    wrapper.unmount()
  })

  it('uses the backend RAG state even when a high score is critical', async () => {
    mocks.getDataQualityOverview.mockResolvedValue(
      overview([{ ...assessedItem, score: '97.00', rag_status: 'red' }]),
    )
    const wrapper = mount(DataQualityOverview)
    await flushPromises()

    const quality = wrapper.get('.marketplace-status-badge')
    expect(quality.text()).toContain('97%')
    expect(quality.classes()).toContain('marketplace-status-badge--danger')
    wrapper.unmount()
  })

  it.each([
    ['healthy', 'green'],
    ['attention', 'amber'],
    ['critical', 'red'],
  ])('toggles the %s metric and synchronizes the sidebar', async (metric, status) => {
    const wrapper = mount(DataQualityOverview)
    await flushPromises()
    await chooseSelectOption(wrapper, 'quality-domain-filter', 'Customer')
    await wrapper.get('.data-quality__pagination button:last-child').trigger('click')
    await flushPromises()

    const card = wrapper.get(`.data-quality__metric--${metric}`)
    await card.trigger('click')
    await flushPromises()
    expect(card.attributes('aria-pressed')).toBe('true')
    expect(wrapper.get<HTMLSelectElement>('#quality-status-filter').element.value).toBe(status)
    expect(mocks.getDataQualityOverview).toHaveBeenLastCalledWith(
      expect.objectContaining({ ragStatus: status, dataDomainId: 8, offset: 0 }),
    )
    expect(window.location.hash).toContain(`quality=${status}`)

    await card.trigger('click')
    await flushPromises()
    expect(card.attributes('aria-pressed')).toBe('false')
    expect(wrapper.get<HTMLSelectElement>('#quality-status-filter').element.value).toBe('')
    await wrapper.get('#quality-status-filter').setValue(status)
    await flushPromises()
    expect(card.attributes('aria-pressed')).toBe('true')
    await wrapper.get('.marketplace-filter-panel__heading button').trigger('click')
    await flushPromises()
    expect(card.attributes('aria-pressed')).toBe('false')
    wrapper.unmount()
  })

  it('restores monitored filtering and keeps its card, checkbox and Clear all in sync', async () => {
    window.history.replaceState(null, '', '#data-quality?monitored=true&quality=red')
    const wrapper = mount(DataQualityOverview)
    await flushPromises()
    const card = wrapper.get('.data-quality__metric')
    const checkbox = wrapper.get<HTMLInputElement>('.data-quality__monitoring-filter input')
    expect(card.attributes('aria-pressed')).toBe('true')
    expect(checkbox.element.checked).toBe(true)
    expect(mocks.getDataQualityOverview).toHaveBeenLastCalledWith(
      expect.objectContaining({ monitoredOnly: true, ragStatus: 'red' }),
    )
    await card.trigger('click')
    await flushPromises()
    expect(checkbox.element.checked).toBe(false)
    expect(mocks.getDataQualityOverview).toHaveBeenLastCalledWith(
      expect.objectContaining({ monitoredOnly: undefined, ragStatus: 'red' }),
    )
    await checkbox.setValue(true)
    await flushPromises()
    expect(card.attributes('aria-pressed')).toBe('true')
    expect(window.location.hash).toContain('monitored=true')
    await wrapper.get('.marketplace-filter-panel__heading button').trigger('click')
    await flushPromises()
    expect(checkbox.element.checked).toBe(false)
    expect(card.attributes('aria-pressed')).toBe('false')
    expect(mocks.getDataQualityOverview).toHaveBeenLastCalledWith(
      expect.objectContaining({ monitoredOnly: undefined, ragStatus: undefined, offset: 0 }),
    )
    expect(window.location.hash).toBe('#data-quality')
    wrapper.unmount()
  })

  it('renders empty and retryable error states without substituting scores', async () => {
    mocks.getDataQualityOverview
      .mockRejectedValueOnce(new Error('Unavailable'))
      .mockResolvedValueOnce(overview([]))
    const wrapper = mount(DataQualityOverview)
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('could not be loaded')
    expect(wrapper.get('.data-quality__metric').attributes('disabled')).toBeDefined()

    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('No data assets to assess yet.')
    expect(wrapper.find('.marketplace-status-badge').exists()).toBe(false)
    wrapper.unmount()
  })

  it.each([
    ['data-quality/checks', 'Quality checks'],
    ['data-quality/datasets', 'Datasets'],
  ])('dispatches %s without fetching the Asset overview', async (route, label) => {
    window.history.replaceState(null, '', `#${route}`)
    const wrapper = mount(DataQualityOverview, {
      global: { stubs: { DataQualityChecksInventory: true, DataQualityDatasetsInventory: true } },
    })
    await flushPromises()
    expect(mocks.getDataQualityOverview).not.toHaveBeenCalled()
    expect(mocks.getDataQualityTrend).not.toHaveBeenCalled()
    expect(wrapper.get('[aria-label="Data Quality views"] [aria-current="page"]').text()).toBe(
      label,
    )
    wrapper.unmount()
  })
})

it('keeps embedded Assets scoped to their Domain after clearing filters', async () => {
  const wrapper = mount(DataQualityOverview, { props: { domainId: 17 } })
  await flushPromises()
  expect(mocks.getDataQualityOverview).toHaveBeenLastCalledWith(
    expect.objectContaining({ dataDomainId: 17 }),
  )
  expect(wrapper.find('#quality-domain-filter-trigger').exists()).toBe(false)
  await wrapper.get('#quality-status-filter').setValue('red')
  await flushPromises()
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Clear all')!
    .trigger('click')
  await flushPromises()
  expect(mocks.getDataQualityOverview).toHaveBeenLastCalledWith(
    expect.objectContaining({ dataDomainId: 17, ragStatus: undefined }),
  )
  wrapper.unmount()
})
