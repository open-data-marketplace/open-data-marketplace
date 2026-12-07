import { mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { chooseSelectOption, flushAsyncViews } from '../../testUtils'
import * as api from '../../services/dataQuality'
import { setAnonymousVisitor } from '../../services/accessState'
import AssetDataQualityPanel from './AssetDataQualityPanel.vue'
import AssetQualityTrend from './AssetQualityTrend.vue'
import type { AssetDetail, AssetRelationship } from '../../services/assets'
import { aggregateFixture } from './qualityFixtures'
import { qualityMeasurement, qualityScore } from './qualityPresentation'

vi.mock('../../services/dataQuality', () => ({
  getAssetQuality: vi.fn(),
  getAssetQualityChecks: vi.fn(),
  getAssetQualityTrend: vi.fn(),
  getAssetQualityHistory: vi.fn(),
  getAssetQualityExecutions: vi.fn(),
  getAssetSodaEvidence: vi.fn(),
  getCheckResultHistory: vi.fn(),
  getCheckTrends: vi.fn(async () => ({ days: 30, items: [] })),
  getCheckHistoryInPeriod: vi.fn(),
}))
const at = '2026-10-28T12:00:00Z'
const result: api.DataQualityResultRead = {
  id: 1,
  check_id: 1,
  execution_id: 4,
  outcome: 'fail',
  record_status: 'current',
  measured_value: '0',
  measured_value_json: null,
  threshold_json: { minimum: 1 },
  message: 'A required customer identifier is missing.',
  executed_at: at,
  created_at: at,
}
const check: api.DataQualityCheckRead = {
  id: 1,
  asset_id: 5,
  name: 'Customer identifiers',
  description: 'Every customer needs an identifier.',
  check_type: 'completeness',
  provider: 'soda',
  external_instance: 'development',
  external_check_id: 'customer-identifiers',
  external_url: 'https://quality.example/check',
  definition: 'missing_count(customer_id) = 0',
  severity: 'critical',
  weight: '1.00',
  status: 'active',
  freshness_interval_hours: 24,
  created_at: at,
  updated_at: at,
  latest_result: result,
}
const assessment: api.DataQualityAssessmentRead = {
  id: 9,
  asset_id: 5,
  score: '96.00',
  coverage: '80.00',
  rag_status: 'red',
  total_checks: 5,
  passed_checks: 2,
  warned_checks: 1,
  failed_checks: 1,
  error_checks: 1,
  missing_checks: 1,
  record_status: 'current',
  policy_version: 'v1',
  assessed_at: at,
  created_at: at,
}
const summary = {
  asset: {
    id: 5,
    name: 'Customer',
    asset_type_id: 3,
    asset_type_name: 'Table',
    source_system_id: null,
  },
  assessment,
  latest_execution_at: at,
  checks: [check],
  check_count: 1,
}
function physicalAsset(code: 'table' | 'column', id = 5): AssetDetail {
  const assetTypeId = code === 'table' ? 3 : 4
  return {
    id,
    asset_type_id: assetTypeId,
    name: 'Customer',
    display_name: null,
    description: null,
    status: 'active',
    origin: 'manual',
    source_system_id: null,
    external_id: null,
    external_qualified_name: null,
    external_url: null,
    metadata_json: null,
    created_at: at,
    updated_at: at,
    first_discovered_at: null,
    last_seen_at: null,
    metadata_updated_at: null,
    asset_type: { id: assetTypeId, code, name: code, icon: null },
    attributes: { items: [], missing_required_codes: [] },
  }
}
function containedColumn(id: number): AssetRelationship {
  return {
    id,
    relationship_type_id: 1,
    source_asset_id: 5,
    target_asset_id: id,
    metadata_json: null,
    created_at: at,
    updated_at: at,
    relationship_type: {
      id: 1,
      code: 'contains',
      name: 'Contains',
      description: null,
      allow_self: false,
      is_active: true,
      is_system_default: true,
      constraints: [],
      created_at: at,
      updated_at: at,
    },
    source_asset: { ...physicalAsset('table'), asset_type: physicalAsset('table').asset_type },
    target_asset: { ...physicalAsset('column', id), name: `Column ${id}` },
  }
}
const trend = {
  points: [
    {
      date: '2026-10-27',
      average_score: null,
      coverage: '0',
      assessed_assets: 0,
      total_assets: 1,
      rag_status: 'unknown' as const,
      assessed_at: null,
    },
    {
      date: '2026-10-28',
      average_score: '96',
      coverage: '80',
      assessed_assets: 1,
      total_assets: 1,
      rag_status: 'red' as const,
      assessed_at: at,
    },
  ],
}
const sodaEvidence: api.DataQualityAssetSodaEvidenceRead = {
  asset_id: 5,
  asset_qualified_name: 'unity_catalog://workspace/catalog/schema/customer',
  datasets: [
    {
      datasource_id: 'source-id',
      datasource_name: 'bnkfrtdldev',
      dataset_id: 'dataset-id',
      dataset_qualified_name: 'bnkfrtdldev/bank/schema/customer',
      dataset_cloud_url: 'https://cloud.soda.io/datasets/dataset-id',
      checks: [
        {
          id: 'check-1',
          name: 'Customer identifier is required',
          description: null,
          definition: 'missing_count(customer_id) = 0',
          check_type: 'missing',
          source: 'soda-contract',
          column: 'customer_id',
          evaluation_status: 'pass',
          last_check_run_time: at,
          last_updated: at,
          cloud_url: 'https://cloud.soda.io/checks/check-1',
        },
      ],
      contracts: [
        {
          id: 'contract-1',
          created: at,
          last_updated: at,
          contents: 'dataset: customer',
          cloud_url: 'https://cloud.soda.io/datasets/dataset-id/contracts/contract-1',
        },
      ],
      scans: [
        {
          id: 'scan-1',
          state: 'completed',
          scan_type: 'contract',
          scan_reference: 'daily-contract',
          scan_time: at,
          started: at,
          ended: at,
          cloud_url: 'https://cloud.soda.io/scans/scan-1',
        },
      ],
    },
  ],
}
beforeEach(() => {
  setAnonymousVisitor(false)
  vi.mocked(api.getCheckTrends).mockResolvedValue({ days: 90, items: [] })
  vi.mocked(api.getAssetQuality).mockResolvedValue(summary)
  vi.mocked(api.getAssetQualityChecks).mockResolvedValue({
    items: [check],
    total: 11,
    offset: 0,
    limit: 10,
    check_types: ['completeness', 'freshness'],
  })
  vi.mocked(api.getAssetQualityTrend).mockResolvedValue(trend)
  vi.mocked(api.getAssetQualityExecutions).mockResolvedValue({
    items: [
      {
        id: 4,
        provider: 'soda',
        external_instance: null,
        external_execution_id: 'run-4',
        execution_status: 'completed',
        started_at: at,
        completed_at: at,
        error_message: null,
        created_at: at,
        results: [result],
      },
    ],
    total: 6,
    offset: 0,
    limit: 5,
  })
  vi.mocked(api.getAssetQualityHistory).mockResolvedValue({
    items: [assessment],
    total: 11,
    offset: 0,
    limit: 10,
  })
  vi.mocked(api.getCheckResultHistory).mockResolvedValue({
    items: [result, { ...result, id: 2, record_status: 'archived' }],
    total: 11,
    offset: 0,
    limit: 10,
  })
  vi.mocked(api.getAssetSodaEvidence).mockResolvedValue(sodaEvidence)
})
afterEach(() => {
  vi.clearAllMocks()
  vi.useRealTimers()
  setAnonymousVisitor(false)
})
describe('Asset Data Quality panel', () => {
  it('keeps dataset navigation and evidence available in the compact layout', async () => {
    const wrapper = mount(AssetDataQualityPanel, {
      props: { assetId: 5, asset: physicalAsset('table'), aggregate: aggregateFixture() },
    })
    await flushAsyncViews()

    // Readers can return to the dataset inventory and reveal the existing filters in place.
    expect(wrapper.get('.asset-quality-detail__return a').attributes('href')).toBe(
      '#data-quality/datasets',
    )
    expect(wrapper.get('input[type="search"]').isVisible()).toBe(true)
    const filterTrigger = wrapper.get('button[aria-controls="asset-quality-filters"]')
    expect(wrapper.get('#asset-quality-filters').attributes('hidden')).toBe('')
    await filterTrigger.trigger('click')
    expect(filterTrigger.attributes('aria-expanded')).toBe('true')
    expect(wrapper.get('#asset-quality-filters').attributes('hidden')).toBeUndefined()
    await wrapper.get('#asset-quality-filters').trigger('keydown', { key: 'Escape' })
    expect(filterTrigger.attributes('aria-expanded')).toBe('false')
    await filterTrigger.trigger('click')
    await wrapper.get('input[type="search"]').trigger('keydown', { key: 'Escape' })
    expect(filterTrigger.attributes('aria-expanded')).toBe('false')
    expect(wrapper.get('summary').text()).toContain('How is this score calculated?')
    expect(wrapper.get('.asset-quality-detail__context summary').text()).toBe(
      'Dataset details & scope',
    )

    // Both chart captions remain readable before the history shortcut switches the active tab.
    const trendPanel = wrapper.get('#asset-quality-panel-trend')
    expect(trendPanel.attributes('hidden')).toBeUndefined()
    expect(trendPanel.text()).toContain('Hover or focus a point')
    expect(trendPanel.text()).toContain('No scan means no observation')
    expect(wrapper.get('#asset-quality-panel-executions').attributes('hidden')).toBe('')
    expect(api.getAssetQualityHistory).not.toHaveBeenCalled()
    await trendPanel.get('.asset-quality__link').trigger('click')
    await flushAsyncViews()
    expect(trendPanel.attributes('hidden')).toBe('')
    expect(wrapper.get('#asset-quality-tab-assessments').attributes('aria-selected')).toBe('true')
    expect(wrapper.get('#asset-quality-panel-assessments').attributes('hidden')).toBeUndefined()
    expect(api.getAssetQualityHistory).toHaveBeenCalledExactlyOnceWith(5, 0)
    wrapper.unmount()
  })

  it('groups table and column evidence, batches real recent history and keeps filtering isolated', async () => {
    const columnCheck = {
      ...check,
      id: 2,
      asset_id: 6,
      name: 'Column completeness',
      current_outcome: 'pass' as const,
      asset: { ...summary.asset, id: 6, name: 'Customer identifier', asset_type_code: 'column' },
    }
    vi.mocked(api.getAssetQualityChecks).mockResolvedValue({
      items: [{ ...check, current_outcome: 'not_evaluated' }, columnCheck],
      total: 2,
      offset: 0,
      limit: 10,
      check_types: ['completeness', 'freshness'],
    })
    vi.mocked(api.getCheckTrends).mockResolvedValue({
      days: 90,
      items: [
        {
          check_id: 1,
          points: [
            { ...result, id: 31, outcome: 'warn', execution_status: 'completed' },
            { ...result, id: 32, outcome: 'pass', execution_status: 'failed' },
          ],
        },
      ],
    })
    const aggregate = aggregateFixture({
      total_checks: 2,
      direct: { ...aggregateFixture().direct, total_checks: 1 },
      contributing_assets: 2,
      assets: aggregateFixture().assets.slice(0, 2),
    })
    const wrapper = mount(AssetDataQualityPanel, {
      props: {
        assetId: 5,
        asset: physicalAsset('table'),
        aggregate,
        columns: [containedColumn(8)],
      },
    })
    await flushAsyncViews()
    expect(wrapper.findAll('.asset-quality__score')).toHaveLength(1)
    expect(wrapper.text()).toContain('Dataset checks')
    expect(wrapper.get('details.asset-quality-detail__group').attributes('open')).toBeDefined()
    expect(wrapper.text()).toContain('Customer identifier')
    expect(wrapper.text()).toContain('Show 1 columns without checks')
    expect(api.getCheckTrends).toHaveBeenCalledExactlyOnceWith([1, 2], 90, 8)
    const tiles = wrapper.findAll('.quality-check-table__tile')
    expect(tiles).toHaveLength(2)
    expect(tiles[0].attributes('aria-label')).toContain('Warn')
    expect(tiles[1].classes()).toContain('quality-check-table__tile--error')
    expect(wrapper.get('.quality-check-table tbody').text()).toContain('Not evaluated')
    await chooseSelectOption(wrapper, 'asset-quality-dimension', 'freshness')
    await flushAsyncViews()
    expect(api.getAssetQualityChecks).toHaveBeenLastCalledWith(5, {
      search: '',
      outcome: '',
      offset: 0,
      includeDescendants: true,
      checkType: 'freshness',
    })
    expect(api.getAssetQuality).toHaveBeenCalledTimes(1)
    expect(api.getAssetQualityTrend).toHaveBeenCalledExactlyOnceWith(5, 30, true)
    expect(api.getAssetQualityExecutions).toHaveBeenCalledExactlyOnceWith(5, 0, true)
    wrapper.unmount()
  })

  it('keeps Column controls and evidence direct without nested column inventory', async () => {
    const ownCheck = { ...check, asset_id: 6, current_outcome: 'fail' as const }
    vi.mocked(api.getAssetQualityChecks).mockResolvedValue({
      items: [ownCheck],
      total: 1,
      offset: 0,
      limit: 10,
    })
    const wrapper = mount(AssetDataQualityPanel, {
      props: {
        assetId: 6,
        asset: physicalAsset('column', 6),
        aggregate: aggregateFixture({ asset_id: 6, contributing_descendant_assets: 0 }),
        columns: [containedColumn(8)],
      },
    })
    await flushAsyncViews()
    expect(wrapper.find('#asset-quality-level').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('Only columns with checks')
    expect(wrapper.text()).not.toContain('Dataset checks')
    expect(wrapper.text()).not.toContain('Column 8')
    expect(wrapper.text()).not.toContain('Contributing asset evidence')
    expect(wrapper.find('.asset-quality-detail__return').exists()).toBe(false)
    expect(api.getAssetQualityChecks).toHaveBeenCalledExactlyOnceWith(6, {
      search: '',
      outcome: '',
      offset: 0,
    })
    expect(api.getAssetQualityTrend).toHaveBeenCalledExactlyOnceWith(6, 30)
    expect(api.getAssetQualityExecutions).toHaveBeenCalledExactlyOnceWith(6, 0)
    expect(api.getCheckTrends).toHaveBeenCalledExactlyOnceWith([1], 90, 8)
    wrapper.unmount()
  })

  it('does not infer unmonitored columns from incomplete contributor or check pages', async () => {
    const invalid = containedColumn(9)
    invalid.relationship_type.is_active = false
    const wrapper = mount(AssetDataQualityPanel, {
      props: {
        assetId: 5,
        asset: physicalAsset('table'),
        aggregate: aggregateFixture({ total_checks: 10, contributing_assets: 25, offset: 10 }),
        columns: [containedColumn(8), invalid],
      },
    })
    await flushAsyncViews()
    expect(wrapper.text()).toContain('Browse 1 other contained columns')
    expect(wrapper.text()).not.toContain('columns without checks')
    expect(wrapper.text()).not.toContain('Column 9')
    await wrapper.get('input[type="checkbox"]').setValue(true)
    expect(wrapper.text()).not.toContain('Browse 1 other contained columns')
    expect(api.getAssetQualityChecks).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('uses scoped server execution counts rather than the projected result array', async () => {
    vi.mocked(api.getAssetQualityExecutions).mockResolvedValue({
      items: [
        {
          id: 4,
          provider: 'soda',
          execution_kind: 'observation',
          external_instance: null,
          external_execution_id: 'long-provider-reference',
          execution_status: 'completed',
          started_at: at,
          completed_at: at,
          error_message: null,
          created_at: at,
          results: [result],
          total_checks: 12,
          passed_checks: 7,
          warned_checks: 2,
          failed_checks: 1,
          error_checks: 2,
        },
      ],
      total: 1,
      offset: 0,
      limit: 5,
    })
    const wrapper = mount(AssetDataQualityPanel, { props: { assetId: 5 } })
    await flushAsyncViews()
    await wrapper.get('#asset-quality-tab-executions').trigger('click')
    const row = wrapper.get('#asset-quality-panel-executions tbody tr')
    expect(row.text()).toContain('Observation #4')
    expect(row.get('[title]').attributes('title')).toBe('long-provider-reference')
    expect(
      row
        .findAll('td')
        .slice(-5)
        .map((cell) => cell.text()),
    ).toEqual(['12', '7', '2', '1', '2'])
    wrapper.unmount()
  })

  it('reports unavailable recent history explicitly and retries only that batch', async () => {
    vi.mocked(api.getCheckTrends).mockRejectedValueOnce(new Error('Unavailable'))
    const wrapper = mount(AssetDataQualityPanel, { props: { assetId: 5 } })
    await flushAsyncViews()
    expect(wrapper.get('[role="alert"]').text()).toContain(
      'Recent check history could not be loaded',
    )
    expect(wrapper.get('tbody').text()).toContain('History unavailable')
    expect(wrapper.get('tbody').text()).not.toContain('No recent results')
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushAsyncViews()
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(api.getAssetQualityChecks).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('uses backend scores and critical RAG without inventing run scores or ignoring errors', async () => {
    const wrapper = mount(AssetDataQualityPanel, { props: { assetId: 5 } })
    await flushAsyncViews()
    expect(wrapper.get('[role="progressbar"]').attributes('aria-valuenow')).toBe('96')
    expect(wrapper.get('.asset-quality__score').text()).toContain('Critical')
    expect(wrapper.text()).toContain('1 technical errors')
    expect(wrapper.text()).toContain('Partial coverage')
    await wrapper.get('#asset-quality-tab-executions').trigger('click')
    const run = wrapper.get('#asset-quality-panel-executions tbody')
    expect(run.text()).toContain('completed')
    expect(run.text()).not.toContain('96%')
    expect(api.getAssetQualityChecks).toHaveBeenCalledWith(5, {
      search: '',
      outcome: '',
      offset: 0,
    })
    expect(api.getAssetQualityHistory).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('shows Soda checks, contract YAML and scan history for mapped datasets', async () => {
    const wrapper = mount(AssetDataQualityPanel, { props: { assetId: 5 } })
    await flushAsyncViews()
    expect(api.getAssetSodaEvidence).toHaveBeenCalledExactlyOnceWith(5)
    await wrapper.get('#asset-quality-tab-soda').trigger('click')
    expect(wrapper.get('#asset-quality-panel-soda').attributes('hidden')).toBeUndefined()
    expect(wrapper.text()).toContain('Customer identifier is required')
    expect(wrapper.text()).toContain('dataset: customer')
    expect(wrapper.text()).toContain('daily-contract')
    expect(wrapper.get('a[href="https://cloud.soda.io/datasets/dataset-id/checks"]').text()).toBe(
      'Open checks in Soda',
    )
    wrapper.unmount()
  })

  it('skips Soda evidence calls for anonymous visitors', async () => {
    setAnonymousVisitor(true)
    const wrapper = mount(AssetDataQualityPanel, { props: { assetId: 5 } })
    await flushAsyncViews()
    expect(api.getAssetSodaEvidence).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain(
      'Sign in as an administrator to view Soda contract and scan evidence.',
    )
    wrapper.unmount()
  })

  it('paginates server reads, resets the page on filtering and retains filters through check history', async () => {
    const wrapper = mount(AssetDataQualityPanel, { props: { assetId: 5 } })
    await flushAsyncViews()
    await wrapper.get('nav[aria-label="Quality check pages"] button:last-child').trigger('click')
    expect(api.getAssetQualityChecks).toHaveBeenLastCalledWith(5, {
      search: '',
      outcome: '',
      offset: 10,
    })
    await chooseSelectOption(wrapper, 'asset-quality-outcome', 'Not evaluated')
    expect(api.getAssetQualityChecks).toHaveBeenLastCalledWith(5, {
      search: '',
      outcome: 'not_evaluated',
      offset: 0,
    })
    await wrapper.get('tbody button').trigger('click')
    await flushAsyncViews()
    const dialog = wrapper.get('dialog')
    expect(dialog.text()).toContain('missing_count(customer_id)')
    expect(dialog.text()).toContain('A required customer identifier is missing.')
    expect(dialog.text()).toContain('archived')
    expect(dialog.get('a').attributes('rel')).toBe('noopener noreferrer')
    await dialog.get('.quality-check-dialog__pagination button:last-child').trigger('click')
    expect(api.getCheckResultHistory).toHaveBeenLastCalledWith(1, 10)
    await dialog.get('[aria-label="Close Customer identifiers"]').trigger('click')
    expect(wrapper.find('dialog').exists()).toBe(false)
    expect(wrapper.get('#asset-quality-outcome').text()).toContain('Not evaluated')
    await wrapper.get('.marketplace-filter-panel__heading button').trigger('click')
    await flushAsyncViews()
    expect(api.getAssetQualityChecks).toHaveBeenLastCalledWith(5, {
      search: '',
      outcome: '',
      offset: 0,
    })
    wrapper.unmount()
  })

  it('debounces name and description search and loads expanded assessment history independently', async () => {
    const wrapper = mount(AssetDataQualityPanel, { props: { assetId: 5 } })
    await flushAsyncViews()
    vi.useFakeTimers()
    await wrapper.get('input').setValue('customer identifier')
    await vi.advanceTimersByTimeAsync(300)
    expect(api.getAssetQualityChecks).toHaveBeenLastCalledWith(5, {
      search: 'customer identifier',
      outcome: '',
      offset: 0,
    })
    await chooseSelectOption(wrapper, 'asset-quality-outcome', 'Not evaluated')
    await wrapper.get('.marketplace-filter-panel__heading button').trigger('click')
    await flushAsyncViews()
    expect(wrapper.get<HTMLInputElement>('#asset-quality-search').element.value).toBe(
      'customer identifier',
    )
    expect(api.getAssetQualityChecks).toHaveBeenLastCalledWith(5, {
      search: 'customer identifier',
      outcome: '',
      offset: 0,
    })
    vi.useRealTimers()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'View history →')!
      .trigger('click')
    await flushAsyncViews()
    expect(api.getAssetQualityHistory).toHaveBeenCalledWith(5, 0)
    await wrapper
      .get('nav[aria-label="Assessment history pages"] button:last-child')
      .trigger('click')
    expect(api.getAssetQualityHistory).toHaveBeenLastCalledWith(5, 10)
    await wrapper.get('#asset-quality-tab-trend').trigger('click')
    await chooseSelectOption(wrapper, 'asset-quality-period', 'Last 90 days')
    expect(api.getAssetQualityTrend).toHaveBeenLastCalledWith(5, 90)
    await wrapper.get('#asset-quality-tab-executions').trigger('click')
    await wrapper.get('nav[aria-label="Execution pages"] button:last-child').trigger('click')
    expect(api.getAssetQualityExecutions).toHaveBeenLastCalledWith(5, 5)
    wrapper.unmount()
  })

  it.each([false, true])(
    'distinguishes no checks from checks without usable results: %s',
    async (configured) => {
      vi.mocked(api.getAssetQuality).mockResolvedValue({
        ...summary,
        latest_execution_at: null,
        assessment: configured
          ? { ...assessment, score: null, rag_status: 'unknown', coverage: '0' }
          : null,
      })
      vi.mocked(api.getAssetQualityChecks).mockResolvedValue({
        items: [],
        total: 0,
        offset: 0,
        limit: 10,
      })
      const wrapper = mount(AssetDataQualityPanel, { props: { assetId: 5 } })
      await flushAsyncViews()
      expect(wrapper.find('[role="progressbar"]').exists()).toBe(false)
      expect(wrapper.get('.asset-quality__score').text()).toContain('Not assessed')
      expect(wrapper.text()).toContain(
        configured ? 'no usable current assessment' : 'No active quality checks',
      )
      expect(wrapper.get('.asset-quality__timestamp span').text()).toBe('Last execution')
      expect(wrapper.get('.asset-quality__timestamp strong').text()).toBe('Never')
      wrapper.unmount()
    },
  )

  it('keeps failures isolated and exposes individual retry actions', async () => {
    vi.mocked(api.getAssetQualityTrend).mockRejectedValueOnce(new Error('Network failed'))
    vi.mocked(api.getAssetQualityChecks).mockRejectedValueOnce(new Error('Network failed'))
    const wrapper = mount(AssetDataQualityPanel, { props: { assetId: 5 } })
    await flushAsyncViews()
    expect(wrapper.get('.asset-quality__score').text()).toContain('96%')
    expect(wrapper.findAll('[role="alert"]')).toHaveLength(2)
    for (const button of wrapper.findAll('[role="alert"] button')) await button.trigger('click')
    await flushAsyncViews()
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(api.getAssetQuality).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it.each([
    ['getAssetQuality', 'Retry current quality'],
    ['getAssetQualityExecutions', 'Retry recent executions'],
  ] as const)('retries %s without discarding other sections', async (method, label) => {
    vi.mocked(api[method]).mockRejectedValueOnce(new Error('Unavailable'))
    const wrapper = mount(AssetDataQualityPanel, { props: { assetId: 5 } })
    await flushAsyncViews()
    expect(wrapper.findAll('[role="alert"]')).toHaveLength(1)
    expect(wrapper.get('table').text()).toContain('Customer identifiers')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === label)!
      .trigger('click')
    await flushAsyncViews()
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it('shows missing results as Not evaluated and never offers unsafe provider links', async () => {
    vi.mocked(api.getAssetQualityChecks).mockResolvedValue({
      items: [{ ...check, latest_result: null, external_url: 'javascript:alert(1)' }],
      total: 1,
      offset: 0,
      limit: 10,
    })
    const wrapper = mount(AssetDataQualityPanel, { props: { assetId: 5 } })
    await flushAsyncViews()
    expect(wrapper.get('table').text()).toContain('Not evaluated')
    await wrapper.get('tbody button').trigger('click')
    await flushAsyncViews()
    expect(wrapper.get('dialog').text()).toContain('No current result is available')
    expect(wrapper.get('dialog').find('a[target="_blank"]').exists()).toBe(false)
    expect(wrapper.get('dialog').find('a[href="#assets/5?tab=data-quality"]').exists()).toBe(true)
    wrapper.unmount()
  })
})

it('renders only observed numeric points on a fixed axis and preserves critical status in tooltips', () => {
  const wrapper = mount(AssetQualityTrend, { props: { trend } })
  expect(wrapper.findAll('circle')).toHaveLength(1)
  expect(wrapper.get('circle').attributes('cy')).toBe('34')
  expect(wrapper.get('circle title').text()).toContain('Critical')
  expect(wrapper.get('circle title').text()).toContain('80% coverage')
  expect(wrapper.get('path').attributes('d')).not.toContain('L')
})

it('keeps wholly unknown history empty instead of drawing a zero-percent line', () => {
  const wrapper = mount(AssetQualityTrend, {
    props: { trend: { points: [{ ...trend.points[0], assessed_at: at }] } },
  })
  expect(wrapper.text()).toContain('No scored historical assessments')
  expect(wrapper.find('svg').exists()).toBe(false)
})

it('formats real zero measurements and only uses explicitly supplied units', () => {
  expect(qualityScore('0')).toBe('0%')
  expect(qualityScore(null)).toBe('Not assessed')
  expect(qualityMeasurement(result)).toBe('0')
  expect(qualityMeasurement({ ...result, measured_value_json: { unit: 'percent' } })).toBe('0%')
  expect(qualityMeasurement({ ...result, measured_value_json: { unit: 'rows' } })).toBe('0 rows')
  expect(
    qualityMeasurement({
      ...result,
      measured_unit: 'percent',
      measured_value_json: { unit: 'rows' },
    }),
  ).toBe('0%')
  expect(
    qualityMeasurement({
      ...result,
      measured_value: null,
      measured_value_json: { columns: ['id', 'name'] },
    }),
  ).toBe('Structured value')
})
