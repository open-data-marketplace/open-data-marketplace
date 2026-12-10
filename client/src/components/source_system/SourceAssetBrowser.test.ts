import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import SourceAssetBrowser from './SourceAssetBrowser.vue'
import SourceDatabaseBrowser from './SourceDatabaseBrowser.vue'
import SourceSystemRecords from './SourceSystemRecords.vue'
import * as api from '../../services/sourceSystems'
import { chooseSelectOption } from '../../testUtils'
import type { SourceAssetRead } from '../../services/generated/source_asset_read'
import type { SourceSystemSyncRunRead } from '../../services/generated/source_system_sync_run_read'
vi.mock('../../services/sourceSystems', async (original) => ({
  ...(await original<typeof import('../../services/sourceSystems')>()),
  listSourceAssets: vi.fn(),
  listSourceRelationships: vi.fn(),
  listSourceSyncRuns: vi.fn(),
}))
const asset: SourceAssetRead = {
  id: 10,
  name: 'orders',
  description: 'Order intake',
  asset_type_code: 'table',
  status: 'active',
  last_seen_at: null,
  database_id: 1,
  database_name: 'analytics',
  descendant_counts: { column: 12 },
  attributes: { row_count: 420 },
  row_count_estimated: true,
}
const wrappers: ReturnType<typeof mount>[] = []
function browser() {
  const wrapper = mount(SourceAssetBrowser, {
    props: {
      systemId: 1,
      kind: 'table',
      containers: [{ id: 1, name: 'analytics', asset_type_code: 'database' }],
    },
  })
  wrappers.push(wrapper)
  return wrapper
}
beforeEach(() => {
  vi.mocked(api.listSourceAssets).mockResolvedValue({ items: [asset], total: 42 })
})
afterEach(() => {
  wrappers.forEach((wrapper) => wrapper.unmount())
  wrappers.length = 0
  vi.resetAllMocks()
  vi.useRealTimers()
})
describe('persisted metadata browser', () => {
  it.each([
    ['catalog', true],
    ['schema', true],
    ['schema', false],
  ] as const)(
    'links %s names to Asset details while retaining selection with auto-select %s',
    async (kind, autoSelect) => {
      // Names are ordinary Asset links; the adjacent contents action does not leave the Source browser.
      vi.mocked(api.listSourceAssets).mockResolvedValueOnce({
        items: [{ ...asset, asset_type_code: kind }],
        total: 1,
      })
      const wrapper = mount(SourceAssetBrowser, { props: { systemId: 1, kind, autoSelect } })
      wrappers.push(wrapper)
      await flushPromises()
      const selected = wrapper.emitted('select')?.length ?? 0
      const name = wrapper.get('a.source-entity-link')
      expect(name.attributes('href')).toBe('#assets/10')
      expect(name.get('[data-asset-kind]').attributes('data-asset-kind')).toBe(kind)
      await name.trigger('click')
      expect(wrapper.emitted('select')?.length ?? 0).toBe(selected)
      await wrapper.get('button[aria-label="View orders"]').trigger('click')
      expect(wrapper.emitted('select')?.length).toBe(selected + 1)
    },
  )
  it('searches every asset kind in the overview using the existing schema-search bookmark', async () => {
    // Catalog names remain searchable even when the URL also remembers a selected schema.
    const previous = window.location.hash
    window.history.replaceState(
      null,
      '',
      '#admin/technical-metadata/source-systems/18?browser_schema_selected=5674&asset_schema_0_q=banking+',
    )
    vi.mocked(api.listSourceAssets).mockResolvedValueOnce({
      items: [{ ...asset, id: 5673, name: 'banking_data', asset_type_code: 'catalog' }],
      total: 1,
    })
    const wrapper = mount(SourceAssetBrowser, {
      props: { systemId: 18, kind: 'asset', stateKey: 'asset_schema_0' },
    })
    wrappers.push(wrapper)
    await flushPromises()
    expect(api.listSourceAssets).toHaveBeenCalledWith(
      18,
      expect.objectContaining({ types: undefined, containerId: undefined, search: 'banking' }),
      expect.any(AbortSignal),
    )
    expect(wrapper.get<HTMLInputElement>('input[type=search]').element.value).toBe('banking ')
    expect(wrapper.get('a.source-entity-link').text()).toContain('banking_data')
    expect(wrapper.findAll('thead th').map((cell) => cell.text())).toContain('Type')
    expect(wrapper.findAll('tbody td')[1].text()).toBe('Catalog')
    window.history.replaceState(null, '', previous || '#')
  })

  it('loads catalogs independently from schemas and shows containment counts', async () => {
    // A selected schema must never narrow the catalog roots.
    vi.mocked(api.listSourceAssets).mockResolvedValueOnce({
      items: [
        {
          ...asset,
          asset_type_code: 'catalog',
          descendant_counts: { schema: 2, table: 7, view: 3, column: 20 },
        },
      ],
      total: 10,
    })
    const wrapper = mount(SourceAssetBrowser, {
      props: {
        systemId: 18,
        kind: 'catalog',
        containers: [{ id: 5674, name: 'customer_core', asset_type_code: 'schema' }],
      },
    })
    wrappers.push(wrapper)
    await flushPromises()
    expect(api.listSourceAssets).toHaveBeenCalledWith(
      18,
      expect.objectContaining({ types: ['catalog'], containerId: undefined, limit: 8 }),
      expect.any(AbortSignal),
    )
    expect(wrapper.findAll('thead th').map((cell) => cell.text())).toEqual([
      'Name',
      'Description',
      'Schemas',
      'Tables',
      'Views',
      'Columns',
      'Last scanned',
      'Details',
    ])
    expect(
      wrapper
        .findAll('tbody td')
        .slice(2, 6)
        .map((cell) => cell.text()),
    ).toEqual(['2', '7', '3', '20'])
    expect(wrapper.get('a.source-entity-link').attributes('href')).toBe('#assets/10')
    expect(wrapper.find('[id=source-container-catalog]').exists()).toBe(false)
    expect(wrapper.text()).toContain('10 catalogs')
  })

  it('labels Unity view namespaces from returned schema metadata', async () => {
    // Top-level browsing may load before the namespace choices; view rows still name their real Schema.
    vi.mocked(api.listSourceAssets).mockResolvedValueOnce({
      items: [
        { ...asset, asset_type_code: 'view', schema_name: 'customer_core', database_name: null },
      ],
      total: 1,
    })
    const wrapper = mount(SourceAssetBrowser, { props: { systemId: 1, kind: 'table' } })
    await flushPromises()
    expect(wrapper.findAll('th').map((cell) => cell.text())).toContain('Schema')
    wrapper.unmount()
  })

  it('selects bookmarked catalogs and scopes their schemas to the selected catalog', async () => {
    const previous = window.location.hash
    window.history.replaceState(
      null,
      '',
      '#admin/technical-metadata/source-systems/18/catalogs?browser_catalog_selected=30&browser_schema_selected=2225',
    )
    const catalogs = [
      { ...asset, id: 20, name: 'customer_analytics', asset_type_code: 'catalog' },
      { ...asset, id: 30, name: 'finance', asset_type_code: 'catalog' },
    ]
    vi.mocked(api.listSourceAssets).mockImplementation(async (_id, options) => ({
      items: options?.types?.[0] === 'catalog' ? catalogs : [],
      total: options?.types?.[0] === 'catalog' ? 2 : 0,
    }))
    const wrapper = mount(SourceDatabaseBrowser, {
      props: { systemId: 18, refreshKey: 0, containers: [], containerType: 'catalog' },
      global: { stubs: { SourceAssetDetails: true } },
    })
    wrappers.push(wrapper)
    try {
      await flushPromises()
      expect(wrapper.get('h2').text()).toBe('Catalogs')
      expect(wrapper.get('[aria-label="Selected catalog"] h3').text()).toBe('finance')
      expect(wrapper.get('.source-selected-row').text()).toContain('finance')
      expect(api.listSourceAssets).toHaveBeenLastCalledWith(
        18,
        expect.objectContaining({ types: ['schema'], containerId: 30 }),
        expect.any(AbortSignal),
      )
      expect(wrapper.get('[role="tabpanel"]').text()).toContain('No schemas discovered yet')
      await wrapper.get('button[aria-label="View customer_analytics"]').trigger('click')
      await flushPromises()
      expect(api.listSourceAssets).toHaveBeenLastCalledWith(
        18,
        expect.objectContaining({ types: ['schema'], containerId: 20 }),
        expect.any(AbortSignal),
      )
      expect(window.location.hash).toContain('browser_catalog_selected=20')
      expect(window.location.hash).toContain('browser_schema_selected=2225')
    } finally {
      wrapper.unmount()
      window.history.replaceState(null, '', previous || '#')
    }
  })

  it('restores a storage tab, scopes its rows, and opens asset details in place', async () => {
    // Bookmarks and each storage tab use the selected catalog's own inventory.
    const previous = window.location.hash
    window.history.replaceState(
      null,
      '',
      '#admin/technical-metadata/source-systems/18/catalogs?browser_catalog_selected=30&browser_catalog_tab=folders',
    )
    vi.mocked(api.listSourceAssets).mockImplementation(async (_id, options) => {
      const kind = options?.types?.[0]
      const item =
        kind === 'catalog'
          ? {
              ...asset,
              id: 30,
              name: 'finance',
              asset_type_code: 'catalog',
              descendant_counts: { volume: 1, directory: 2, file: 3 },
            }
          : { ...asset, id: 40, name: `storage-${kind}`, asset_type_code: kind ?? 'file' }
      return { items: [item], total: 1 }
    })
    const wrapper = mount(SourceDatabaseBrowser, {
      props: { systemId: 18, refreshKey: 0, containers: [], containerType: 'catalog' },
      global: { stubs: { SourceAssetDetails: true } },
    })
    try {
      await flushPromises()
      const activeTab = wrapper.get('[role="tab"][aria-selected="true"]')
      expect(activeTab.attributes('id')).toBe('source-browser-folders-tab')
      expect(activeTab.get('.marketplace-page-navigation__count').text()).toBe('2')
      expect(api.listSourceAssets).toHaveBeenLastCalledWith(
        18,
        expect.objectContaining({ types: ['directory'], containerId: 30 }),
        expect.any(AbortSignal),
      )
      await wrapper.get('button[aria-label="View storage-directory"]').trigger('click')
      expect(wrapper.findComponent({ name: 'SourceAssetDetails' }).props('assetId')).toBe(40)
      expect(wrapper.get('a.source-entity-link[href="#assets/40"]').text()).toBe(
        'storage-directory',
      )
      for (const [tab, kind, count] of [
        ['files', 'file', 3],
        ['volumes', 'volume', 1],
      ]) {
        const button = wrapper.get(`#source-browser-${tab}-tab`)
        expect(button.text()).toContain(String(count))
        await button.trigger('click')
        await flushPromises()
        expect(window.location.hash).toContain(`browser_catalog_tab=${tab}`)
        expect(api.listSourceAssets).toHaveBeenLastCalledWith(
          18,
          expect.objectContaining({ types: [kind], containerId: 30 }),
          expect.any(AbortSignal),
        )
        expect(wrapper.get('[role="tabpanel"] tbody').text()).toContain(`storage-${kind}`)
        expect(wrapper.findComponent({ name: 'SourceAssetDetails' }).exists()).toBe(false)
      }
    } finally {
      wrapper.unmount()
      window.history.replaceState(null, '', previous || '#')
    }
  })

  it('opens catalog schemas by default and resets contents when selecting another catalog', async () => {
    vi.mocked(api.listSourceAssets).mockImplementation(async (_id, options) => ({
      items:
        options?.types?.[0] === 'catalog'
          ? [
              { ...asset, id: 20, name: 'customer_analytics', asset_type_code: 'catalog' },
              { ...asset, id: 30, name: 'finance', asset_type_code: 'catalog' },
            ]
          : [],
      total: options?.types?.[0] === 'catalog' ? 2 : 0,
    }))
    const wrapper = mount(SourceDatabaseBrowser, {
      props: { systemId: 18, refreshKey: 0, containers: [], containerType: 'catalog' },
      global: { stubs: { SourceAssetDetails: true } },
    })
    wrappers.push(wrapper)
    await flushPromises()
    expect(wrapper.get('[aria-label="Selected catalog"] h3').text()).toBe('customer_analytics')
    expect(
      wrapper
        .findAll('nav[aria-label="Catalog contents"] .marketplace-page-navigation__label')
        .map((label) => label.text()),
    ).toEqual(['Schemas', 'Tables', 'Views', 'Volumes', 'Folders', 'Files', 'Details'])
    await wrapper.get('nav[aria-label="Catalog contents"] button:last-child').trigger('click')
    expect(wrapper.findComponent({ name: 'SourceAssetDetails' }).props('assetId')).toBe(20)
    await wrapper.get('button[aria-label="View finance"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="tab"][aria-selected="true"]').text()).toBe('Schemas')
    expect(wrapper.findComponent({ name: 'SourceAssetDetails' }).exists()).toBe(false)
    await wrapper.setProps({ refreshKey: 1 })
    await flushPromises()
    expect(api.listSourceAssets).toHaveBeenLastCalledWith(
      18,
      expect.objectContaining({ types: ['schema'], containerId: 30 }),
      expect.any(AbortSignal),
    )
  })

  it('aligns schema descriptions and containment counts with the correct headers', async () => {
    // Unity Catalog schemas use the same description/count columns as database containers.
    vi.mocked(api.listSourceAssets).mockResolvedValueOnce({
      items: [
        {
          ...asset,
          asset_type_code: 'schema',
          descendant_counts: { table: 7, view: 2, column: 100 },
        },
      ],
      total: 1,
    })
    const wrapper = mount(SourceAssetBrowser, { props: { systemId: 1, kind: 'schema' } })
    wrappers.push(wrapper)
    await flushPromises()
    expect(wrapper.findAll('thead th').map((cell) => cell.text())).toEqual([
      'Name',
      'Description',
      'Tables',
      'Views',
      'Columns',
      'Last scanned',
      'Details',
    ])
    const cells = wrapper.findAll('tbody tr')[0].findAll('td')
    expect(cells).toHaveLength(7)
    expect(cells[1].text()).toBe('Order intake')
    expect(cells.slice(2, 5).map((cell) => cell.text())).toEqual(['7', '2', '100'])
  })
  it('links table assets to the asset detail page and preserves backend metadata', async () => {
    const wrapper = browser()
    await flushPromises()
    expect(wrapper.text()).toContain('of 42 tables and views')
    expect(wrapper.text()).toContain('12')
    expect(wrapper.text()).toContain('≈ 420')
    expect(wrapper.text()).toContain('Estimated rows')
    expect(wrapper.get('a.source-entity-link').attributes('href')).toBe('#assets/10')
    expect(wrapper.get('a.source-icon-button').attributes('href')).toBe('#assets/10')
  })
  it('links column assets to the asset detail page', async () => {
    vi.mocked(api.listSourceAssets).mockResolvedValueOnce({
      items: [{ ...asset, id: 11, name: 'order_id', asset_type_code: 'column' }],
      total: 1,
    })
    const wrapper = mount(SourceAssetBrowser, { props: { systemId: 1, kind: 'column' } })
    wrappers.push(wrapper)
    await flushPromises()
    expect(wrapper.get('a.source-entity-link').attributes('href')).toBe('#assets/11')
    expect(wrapper.get('a.source-icon-button').attributes('href')).toBe('#assets/11')
  })
  it('keeps database rows selectable for browsing their contents', async () => {
    vi.mocked(api.listSourceAssets).mockResolvedValueOnce({
      items: [{ ...asset, asset_type_code: 'database', descendant_counts: { table: 2 } }],
      total: 1,
    })
    const wrapper = mount(SourceAssetBrowser, { props: { systemId: 1, kind: 'database' } })
    wrappers.push(wrapper)
    await flushPromises()
    await wrapper.get('button.source-entity-link').trigger('click')
    expect(wrapper.emitted('select')?.[0]?.[0]).toMatchObject({ id: 10 })
  })
  it('passes pagination to the server', async () => {
    const wrapper = browser()
    await flushPromises()
    await wrapper.get('button[aria-label="Page 2"]').trigger('click')
    await flushPromises()
    expect(api.listSourceAssets).toHaveBeenLastCalledWith(
      1,
      expect.objectContaining({ offset: 8, limit: 8 }),
      expect.any(AbortSignal),
    )
  })
  it('debounces search and resets pagination', async () => {
    vi.useFakeTimers()
    const wrapper = browser()
    await flushPromises()
    await wrapper.get('input[type="search"]').setValue('invoice')
    expect(api.listSourceAssets).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(250)
    expect(api.listSourceAssets).toHaveBeenLastCalledWith(
      1,
      expect.objectContaining({ search: 'invoice', offset: 0 }),
      expect.any(AbortSignal),
    )
  })
  it('filters types and databases using server query parameters', async () => {
    const wrapper = browser()
    await flushPromises()
    await chooseSelectOption(wrapper, 'source-type-all', 'View')
    await flushPromises()
    expect(api.listSourceAssets).toHaveBeenLastCalledWith(
      1,
      expect.objectContaining({ types: ['view'] }),
      expect.any(AbortSignal),
    )
    await chooseSelectOption(wrapper, 'source-container-table', 'analytics (database)')
    await flushPromises()
    expect(api.listSourceAssets).toHaveBeenLastCalledWith(
      1,
      expect.objectContaining({ containerId: 1 }),
      expect.any(AbortSignal),
    )
  })
  it('shows sanitized failures and explicit empty states', async () => {
    vi.mocked(api.listSourceAssets).mockRejectedValueOnce(new Error('private-driver-detail'))
    const wrapper = browser()
    await flushPromises()
    expect(wrapper.text()).toContain('Unable to load tables and views')
    expect(wrapper.text()).not.toContain('private-driver-detail')
    vi.mocked(api.listSourceAssets).mockResolvedValueOnce({ items: [], total: 0 })
    await wrapper.get('.source-error button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('No tables and views discovered yet')
  })
  it('renders real nullable/native column attributes', async () => {
    vi.mocked(api.listSourceAssets).mockResolvedValueOnce({
      items: [
        {
          ...asset,
          name: 'price',
          asset_type_code: 'column',
          table_name: 'orders',
          attributes: { native_type: 'decimal(12,2)', nullable: false },
        },
      ],
      total: 1,
    })
    const wrapper = mount(SourceAssetBrowser, { props: { systemId: 1, kind: 'column' } })
    wrappers.push(wrapper)
    await flushPromises()
    expect(wrapper.text()).toContain('decimal(12,2)')
    expect(wrapper.text()).toContain('No')
  })
  it('shows database counts and selects a real database before nested tab switching', async () => {
    const wrapper = mount(SourceDatabaseBrowser, {
      props: { systemId: 1, refreshKey: 0, containers: [] },
      global: { stubs: { SourceAssetBrowser: true, SourceAssetDetails: true } },
    })
    wrappers.push(wrapper)
    wrapper.findComponent(SourceAssetBrowser).vm.$emit('select', {
      ...asset,
      id: 1,
      name: 'analytics',
      asset_type_code: 'database',
      descendant_counts: { table: 42, view: 2, column: 100 },
    })
    await wrapper.vm.$nextTick()
    expect(wrapper.get('section[aria-label="Selected database"]').text()).toContain('analytics')
    expect(
      wrapper.findAll('nav[aria-label="Database contents"] button').map((button) => button.text()),
    ).toEqual(['Tables', 'Views', 'Details'])
    await wrapper.get('nav[aria-label="Database contents"] button:nth-child(2)').trigger('click')
    expect(wrapper.findAllComponents(SourceAssetBrowser)[1]?.props('kind')).toBe('view')
    await wrapper.get('nav[aria-label="Database contents"] button:nth-child(3)').trigger('click')
    expect(wrapper.findComponent({ name: 'SourceAssetDetails' }).exists()).toBe(true)
  })
  it('shows Unity Catalog schemas as top-level containers', async () => {
    const schema: SourceAssetRead = {
      ...asset,
      id: 20,
      name: 'bronze_crm',
      asset_type_code: 'schema',
      descendant_counts: { table: 7, column: 100 },
    }
    vi.mocked(api.listSourceAssets).mockResolvedValue({ items: [schema], total: 3 })
    const wrapper = mount(SourceDatabaseBrowser, {
      props: {
        systemId: 1,
        refreshKey: 0,
        containers: [{ id: 20, name: 'bronze_crm', asset_type_code: 'schema' }],
        containerType: 'schema',
      },
      global: { stubs: { SourceAssetBrowser: true, SourceAssetDetails: true } },
    })
    wrappers.push(wrapper)
    expect(wrapper.get('h2').text()).toBe('Schemas')
    const browserComponent = wrapper.findComponent(SourceAssetBrowser)
    expect(browserComponent.props('kind')).toBe('schema')
    browserComponent.vm.$emit('select', schema)
    await wrapper.vm.$nextTick()
    expect(wrapper.get('section[aria-label="Selected schema"]').text()).toContain('bronze_crm')
    expect(
      wrapper.findAll('nav[aria-label="Schema contents"] button').map((button) => button.text()),
    ).toEqual(['Tables', 'Views', 'Details'])
    await wrapper.get('nav[aria-label="Schema contents"] button:first-child').trigger('click')
    expect(wrapper.findAllComponents(SourceAssetBrowser)[1]?.props('kind')).toBe('table')
    expect(wrapper.findAllComponents(SourceAssetBrowser)[1]?.props('containerId')).toBe(20)
  })
  it('uses persisted relationships and exposes endpoint details actions', async () => {
    vi.mocked(api.listSourceRelationships).mockResolvedValue({
      items: [
        {
          id: 1,
          source_asset_id: 1,
          source_name: 'analytics',
          target_asset_id: 10,
          target_name: 'orders',
          relationship_type_code: 'contains',
          relationship_type_name: 'Contains',
        },
      ],
      total: 50,
    })
    const wrapper = mount(SourceSystemRecords, {
      props: { systemId: 1, kind: 'relationships', refreshKey: 0 },
    })
    wrappers.push(wrapper)
    await flushPromises()
    expect(wrapper.text()).toContain('Contains')
    expect(wrapper.text()).toContain('of 50 relationships')
    await wrapper.get('tbody button').trigger('click')
    expect(wrapper.emitted('asset')).toEqual([[1]])
  })
  it('renders every real scan status without exposing raw stored diagnostics', async () => {
    const statuses: SourceSystemSyncRunRead['status'][] = [
      'queued',
      'running',
      'succeeded',
      'partially_succeeded',
      'failed',
      'cancelled',
    ]
    vi.mocked(api.listSourceSyncRuns).mockResolvedValue({
      items: statuses.map((status, id) => ({
        id,
        source_system_id: 1,
        trigger_type: 'manual',
        status,
        scope_json: null,
        started_at: '2026-10-15T12:00:00',
        completed_at: '2026-10-15T12:00:10',
        heartbeat_at: null,
        created_at: '',
        updated_at: '',
        assets_discovered: 1,
        assets_created: 1,
        assets_updated: 0,
        assets_unchanged: 0,
        relationships_created: 0,
        attributes_updated: 0,
        assets_marked_missing: 0,
        databases_discovered: 1,
        schemas_discovered: 0,
        tables_discovered: 0,
        views_discovered: 0,
        columns_discovered: 0,
        error_code: status === 'failed' ? 'connector_connection' : null,
        error_message: 'private diagnostic',
      })),
      total: 6,
    })
    const wrapper = mount(SourceSystemRecords, {
      props: { systemId: 1, kind: 'history', refreshKey: 0 },
    })
    wrappers.push(wrapper)
    await flushPromises()
    for (const label of [
      'Queued',
      'Running',
      'Succeeded',
      'Partially succeeded',
      'Failed',
      'Cancelled',
    ])
      expect(wrapper.text()).toContain(label)
    expect(wrapper.text()).toContain('10s')
    expect(wrapper.text()).not.toContain('private diagnostic')
    await wrapper.get('[aria-label="Toggle details for scan 4"]').trigger('click')
    expect(wrapper.text()).toContain('connector_connection')
    expect(wrapper.text()).not.toContain('private diagnostic')
  })
})

it.each([0, 2, 6])(
  'selects catalog cell %i without navigating and keeps asset links independent',
  async (cellIndex) => {
    // Selecting a catalog updates local contents; only its name link opens the Asset page.
    vi.mocked(api.listSourceAssets).mockResolvedValue({
      items: [{ ...asset, asset_type_code: 'catalog' }],
      total: 1,
    })
    const wrapper = mount(SourceAssetBrowser, {
      props: { systemId: 1, kind: 'catalog', autoSelect: true, selectedId: 10 },
    })
    wrappers.push(wrapper)
    await flushPromises()
    const initial = wrapper.emitted('select')?.length ?? 0
    const row = wrapper.get('tbody tr')
    expect(row.attributes('aria-selected')).toBe('true')
    await row.findAll('td')[cellIndex].trigger('click')
    expect(wrapper.emitted('select')?.length).toBe(initial + 1)
    await row.get('a.source-entity-link').trigger('click')
    expect(wrapper.emitted('select')?.length).toBe(initial + 1)
    expect(row.get('a.source-entity-link').attributes('href')).toBe('#assets/10')
    await row.get('button').trigger('click')
    expect(wrapper.emitted('select')?.length).toBe(initial + 2)
  },
)
