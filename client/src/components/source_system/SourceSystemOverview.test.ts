import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import SourceSystemOverview from './SourceSystemOverview.vue'
import { getSourceSystemOverview } from '../../services/sourceSystems'
import type { SourceSystemOverviewRead } from '../../services/generated/source_system_overview_read'
import type { SourceSystemDetailRead } from '../../services/generated/source_system_detail_read'
import type { SourceOverviewScan } from '../../services/generated/source_overview_scan'
vi.mock('../../services/sourceSystems', () => ({ getSourceSystemOverview: vi.fn() }))

// Recorded facts are intentionally different from the visual mockup to catch hard-coded metrics.
const source: SourceSystemDetailRead = {
  id: 1,
  code: 'source',
  name: 'Source',
  source_type: 'mysql',
  environment: 'Development',
  is_active: true,
  description: 'Source description',
  external_url: null,
  application_owner_id: null,
  asset_count: 45,
  created_at: '',
  updated_at: '',
  connection_configured: true,
  credentials_configured: true,
  connection_health: 'succeeded',
  last_connection_test_at: '2026-11-15T09:42:00Z',
  sync_status: 'succeeded',
  latest_sync_run: null,
  last_successful_sync_at: '2026-11-15T09:45:00Z',
  next_scheduled_sync_at: null,
  asset_counts: { database: 1, schema: 0, table: 12, view: 2, column: 30 },
  relationship_count: 44,
}
const scan: SourceOverviewScan = {
  id: 2,
  status: 'succeeded',
  created_at: '2026-11-15T09:42:46Z',
  started_at: '2026-11-15T09:42:46Z',
  completed_at: '2026-11-15T09:45:00Z',
  assets_created: 18,
  assets_updated: 42,
  assets_marked_missing: 0,
}
const summary: SourceSystemOverviewRead = {
  days: 30,
  period_started_at: '2026-10-16T12:00:00Z',
  as_of: '2026-11-15T12:00:00Z',
  scans_total: 12,
  scans_succeeded: 10,
  scans_partial: 1,
  assets_created: 400,
  chart_scans: [scan],
  recent_scans: [scan],
  latest_completed_scan: scan,
  last_successful_scan: scan,
}
const wrappers: ReturnType<typeof mount>[] = []
function dashboard(
  system: import('../../services/sourceSystems').SourceSystemDetailView = source,
  quality = false,
) {
  // Mount the real dashboard so rendering, data loading and navigation remain one contract.
  const wrapper = mount(SourceSystemOverview, {
    props: { system, refreshKey: 1, canScan: true, quality, canManageCatalogMapping: quality },
  })
  wrappers.push(wrapper)
  return wrapper
}
beforeEach(() => {
  vi.mocked(getSourceSystemOverview).mockResolvedValue(summary)
})
afterEach(() => {
  wrappers.forEach((wrapper) => wrapper.unmount())
  wrappers.length = 0
  vi.resetAllMocks()
})
describe('Source overview evidence and trends', () => {
  it('shows synthetic provenance only when the source has no saved connection', async () => {
    const regular = dashboard(source)
    const configured = dashboard({ ...source, description: 'Synthetic Unity Catalog portfolios' })
    const hostnameOnly = dashboard({
      ...source,
      description: 'Synthetic Unity Catalog portfolios',
      credentials_configured: false,
    })
    const projection = dashboard({
      ...source,
      description: 'Synthetic description with hidden connection details',
      connection_configured: false,
      credentials_configured: false,
      catalogueProjection: true,
    })
    const unconnected = dashboard({
      ...source,
      source_type: 'synthetic',
      connection_configured: false,
      credentials_configured: false,
    })
    await flushPromises()

    expect(regular.find('[aria-label="Synthetic data source"]').exists()).toBe(false)
    for (const connected of [configured, hostnameOnly, projection])
      expect(connected.find('[aria-label="Synthetic data source"]').exists()).toBe(false)
    expect(configured.get('[aria-label="Source health"]').text()).toContain('Latest checks passed')
    expect(unconnected.get('[aria-label="Synthetic data source"]').text()).toContain(
      "Demo metadata can't be scanned.",
    )
  })

  it('shows a single current root for physical sources and omits quality-only providers', async () => {
    // A Source System has no invented Catalog parent, and Soda is a quality provider only.
    const physical = dashboard(source)
    await flushPromises()
    expect(physical.get('.asset-hierarchy').findAll('li')).toHaveLength(1)
    expect(physical.get('.asset-hierarchy [aria-current="page"]').text()).toContain(source.name)
    expect(physical.find('.asset-hierarchy a').exists()).toBe(false)
    const quality = dashboard({ ...source, source_type: 'soda' }, true)
    await flushPromises()
    expect(quality.find('.asset-hierarchy').exists()).toBe(false)
  })

  it.each([false, true])(
    'announces a pending statistics read once for quality=%s',
    async (quality) => {
      // Metric cards use placeholders while one visible status describes their shared request.
      let finish!: (value: SourceSystemOverviewRead) => void
      vi.mocked(getSourceSystemOverview).mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            finish = resolve
          }),
      )
      const wrapper = dashboard({ ...source, source_type: quality ? 'soda' : 'mysql' }, quality)
      await flushPromises()
      expect(wrapper.text().match(/Loading scan statistics…/g)).toHaveLength(1)
      expect(wrapper.text().match(/Loading/g)).toHaveLength(1)
      expect(wrapper.get('[role="status"]').text()).toBe('Loading scan statistics…')
      expect(wrapper.get('[role="status"]').classes()).not.toContain('sr-only')
      expect(wrapper.text()).not.toContain('Statistics unavailable')
      expect(wrapper.text()).not.toContain('No completed scans in this period')
      finish({ ...summary, quality_metrics_json: { checks_created: 400 } })
      await flushPromises()
      expect(wrapper.find('[role="status"]').exists()).toBe(false)
      expect(wrapper.get('.source-dashboard-kpis').text()).toContain('+400')
    },
  )

  it('uses quality counters for retained checks, additions, collection and recent scans', async () => {
    vi.mocked(getSourceSystemOverview).mockResolvedValue({
      ...summary,
      quality_check_count: 27,
      quality_metrics_json: {
        checks_created: 41,
        checks_seen: 210,
        checks_updated: 20,
        results_created: 112,
        results_duplicate: 19,
        mapping_failures: 8,
        results_skipped: 5,
      },
      chart_scans: [
        { ...scan, quality_metrics_json: { checks_created: 3 } },
        { ...scan, id: 3, quality_metrics_json: { checks_created: 0 } },
        { ...scan, id: 4, quality_metrics_json: null },
      ],
      recent_scans: [
        {
          ...scan,
          quality_metrics_json: { checks_created: 3, results_created: 7, results_duplicate: 2 },
        },
      ],
    })
    const wrapper = dashboard({ ...source, source_type: 'soda', asset_count: 999 }, true)
    await flushPromises()
    expect(wrapper.get('.source-health h2').text()).toBe('Latest quality scan completed')
    expect(wrapper.get('.source-dashboard-kpis').text()).toContain('Quality checks27')
    expect(wrapper.get('.source-dashboard-kpis').text()).toContain('+41')
    expect(wrapper.get('.source-additions-total').text()).toContain('+3')
    expect(wrapper.findAll('.source-chart-bar')).toHaveLength(2)
    expect(wrapper.get('.source-additions-chart desc').text()).toContain('3 new quality checks')
    expect(
      wrapper
        .get('.source-composition')
        .findAll('dd')
        .map((item) => item.text()),
    ).toEqual(['210', '20', '112', '19', '8', '5'])
    expect(
      wrapper
        .get('.source-recent-scans tbody tr')
        .findAll('td')
        .slice(2, 5)
        .map((item) => item.text()),
    ).toEqual(['3', '7', '2'])
    expect(wrapper.text()).not.toMatch(/assets|metadata|latest checks passed/i)
    await wrapper.get('.source-composition a').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['catalog-mapping']])
    await wrapper.setProps({ canManageCatalogMapping: false })
    expect(wrapper.find('.source-composition a').exists()).toBe(false)
    expect(wrapper.find('.source-recent-scans a').exists()).toBe(false)
  })
  it('keeps unmeasured quality counters unavailable and supports the first quality scan', async () => {
    vi.mocked(getSourceSystemOverview).mockResolvedValue({
      ...summary,
      quality_check_count: 0,
      quality_metrics_json: {},
      chart_scans: [{ ...scan, quality_metrics_json: null }],
      recent_scans: [{ ...scan, quality_metrics_json: null }],
    })
    const wrapper = dashboard({ ...source, source_type: 'soda' }, true)
    await flushPromises()
    expect(wrapper.text()).toContain('Check additions unavailable for this period')
    expect(
      wrapper
        .get('.source-composition')
        .findAll('dd')
        .map((item) => item.text()),
    ).toEqual(['—', '—', '—', '—', '—', '—'])
    expect(wrapper.get('.source-first-scan button').text()).toBe('Scan quality')
    await wrapper.get('.source-first-scan button').trigger('click')
    expect(wrapper.emitted('scan')).toHaveLength(1)
    await wrapper.setProps({ canScan: false })
    expect(wrapper.find('.source-first-scan button').exists()).toBe(false)
  })
  it.each(['unity_catalog', 'databricks_unity_catalog', 'mysql'])(
    'shows storage counts only for Unity Catalog sources (%s)',
    async (sourceType) => {
      // Relational counts remain visible alongside the source's discovered storage Assets.
      const wrapper = dashboard({
        ...source,
        source_type: sourceType,
        asset_counts: { ...source.asset_counts, volume: 3, directory: 14, file: 127 },
      })
      await flushPromises()
      const composition = wrapper.get('.source-composition')
      expect(composition.text()).toContain('Tables12')
      const storageRows = composition
        .findAll('dl > div')
        .filter((row) => ['Volumes', 'Folders', 'Files'].includes(row.get('dt').text()))
      expect(storageRows.map((row) => row.text())).toEqual(
        sourceType === 'mysql' ? [] : ['Volumes3', 'Folders14', 'Files127'],
      )
    },
  )

  it('separates complete period totals from chart samples and retains real composition', async () => {
    // A chart sample must never masquerade as the period total or an inventory-growth series.
    const wrapper = dashboard()
    await flushPromises()
    expect(wrapper.get('.source-health').text()).toContain('Latest checks passed')
    expect(wrapper.get('.source-health').text()).toContain('Recorded checks, not live monitoring')
    expect(wrapper.get('.source-dashboard-kpis').text()).toContain('+400')
    expect(wrapper.get('.source-dashboard-kpis').text()).toContain('10 of 12')
    expect(wrapper.get('.source-additions-total').text()).toContain('+18')
    expect(wrapper.get('.source-chart-footer').text()).toContain('Latest 10 of 12 scans')
    expect(wrapper.get('.source-additions-chart').attributes('role')).toBe('img')
    expect(wrapper.get('.source-composition').text()).toContain('Tables12')
    expect(wrapper.get('.source-recent-scans').text()).toContain('2m 14s')
    expect(wrapper.get('.source-health').text()).toContain('Not scheduled')
  })
  it.each([
    [{ connection_health: 'failed' }, 'Source needs attention'],
    [{ sync_status: 'partially_succeeded' }, 'Source needs attention'],
    [{ sync_status: 'running' }, 'Metadata scan in progress'],
    [{ connection_health: 'untested' }, 'Checks incomplete'],
    [{ sync_status: 'cancelled' }, 'Checks incomplete'],
    [{ is_active: false }, 'Source system inactive'],
  ] as const)(
    'reports incomplete or unsuccessful evidence honestly (%s)',
    async (change, label) => {
      // Each non-healthy state remains explicitly named rather than inheriting a green summary.
      const wrapper = dashboard({ ...source, ...change })
      await flushPromises()
      expect(wrapper.get('.source-health h2').text()).toBe(label)
    },
  )
  it('loads a selected period and ignores a superseded response', async () => {
    // A slower old-period response must not overwrite the user's newest selection.
    let resolve!: (value: SourceSystemOverviewRead) => void
    vi.mocked(getSourceSystemOverview).mockImplementationOnce(
      () =>
        new Promise((done) => {
          resolve = done
        }),
    )
    const wrapper = dashboard()
    await wrapper.get('select').setValue('7')
    await flushPromises()
    expect(getSourceSystemOverview).toHaveBeenLastCalledWith(1, 7)
    resolve({ ...summary, assets_created: 999 })
    await flushPromises()
    expect(wrapper.get('.source-dashboard-kpis').text()).toContain('+400')
    expect(wrapper.get('.source-dashboard-kpis').text()).not.toContain('+999')
  })
  it('shows unavailable statistics without replacing inventory, and retries', async () => {
    // A failed history read is unknown data, not a successful empty period.
    vi.mocked(getSourceSystemOverview).mockRejectedValueOnce(new Error('private-details'))
    const wrapper = dashboard()
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Unable to load scan statistics')
    expect(wrapper.get('.source-dashboard-kpis').text()).toContain('45')
    expect(wrapper.text()).not.toContain('private-details')
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(wrapper.get('.source-dashboard-kpis').text()).toContain('+400')
  })
  it('shows empty scans and routes browse/history through the detail page', async () => {
    // Empty scan history remains available without duplicating the page header action.
    vi.mocked(getSourceSystemOverview).mockResolvedValue({
      ...summary,
      scans_total: 0,
      scans_succeeded: 0,
      scans_partial: 0,
      assets_created: 0,
      chart_scans: [],
      recent_scans: [],
      latest_completed_scan: null,
      last_successful_scan: null,
    })
    const wrapper = dashboard({
      ...source,
      asset_count: 0,
      sync_status: null,
      last_successful_sync_at: null,
    })
    await flushPromises()
    expect(wrapper.text()).toContain('No completed scans in this period')
    expect(wrapper.find('.source-first-scan').exists()).toBe(false)
    await wrapper.get('.source-recent-scans .source-dashboard-link').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['history']])
  })
})
