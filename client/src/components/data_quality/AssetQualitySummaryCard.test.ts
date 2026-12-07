import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import { flushAsyncViews } from '../../testUtils'
import DataQualitySummaryCard from './DataQualitySummaryCard.vue'
import AssetQualitySummaryCard from './AssetQualitySummaryCard.vue'
import AssetQualityHierarchySummary from './AssetQualityHierarchySummary.vue'
import DataProductQualityCard from '../data_product/DataProductQualityCard.vue'
import { aggregateFixture } from './qualityFixtures'

describe('shared quality summary', () => {
  it('does not confuse equal numerical scores with direct-only evidence', () => {
    const wrapper = mount(AssetQualityHierarchySummary, {
      props: { assetId: 5, assessment: aggregateFixture(), loading: false, error: '' },
    })
    expect(wrapper.findAll('.asset-quality__score')).toHaveLength(1)
    expect(wrapper.text()).toContain('contained evidence is included')
    expect(wrapper.text()).not.toContain('all contributing checks are on this asset')
  })

  it('preserves differing direct and effective scores and omits meaningless Column contributor tables', async () => {
    const value = aggregateFixture({ score: '60.00' })
    const wrapper = mount(AssetQualityHierarchySummary, {
      props: { assetId: 5, assessment: value, loading: false, error: '' },
    })
    expect(wrapper.get('.asset-quality__comparison').text()).toContain('Effective quality: 60%')
    expect(wrapper.get('.asset-quality__comparison').text()).toContain('Direct quality: 90%')
    await wrapper.setProps({
      assetType: 'column',
      assessment: { ...value, score: '90', contributing_descendant_assets: 0 },
    })
    expect(wrapper.text()).toContain('all contributing checks are on this column')
    expect(wrapper.find('table').exists()).toBe(false)
  })

  it('never uses assessment time as the execution time', () => {
    const wrapper = mount(AssetQualityHierarchySummary, {
      props: {
        assetId: 5,
        assessment: null,
        directAssessment: {
          id: 1,
          asset_id: 5,
          score: null,
          coverage: '0',
          rag_status: 'unknown',
          total_checks: 0,
          passed_checks: 0,
          warned_checks: 0,
          failed_checks: 0,
          error_checks: 0,
          missing_checks: 0,
          record_status: 'current',
          policy_version: 'v1',
          assessed_at: '2026-11-21T12:00:00Z',
          created_at: '2026-11-21T12:00:00Z',
        },
        latestExecutionAt: null,
        loading: false,
        error: '',
      },
    })
    // The label and value render separately so the compact layout does not affect the assertion.
    const execution = wrapper.get('.asset-quality__timestamp')
    expect(execution.get('span').text()).toBe('Last execution')
    expect(execution.get('strong').text()).toBe('Never')
    expect(wrapper.find('[role="progressbar"]').exists()).toBe(false)
  })
  it.each([
    ['green', 'Healthy'],
    ['amber', 'Needs attention'],
    ['red', 'Critical'],
    ['unknown', 'Insufficient coverage'],
  ] as const)('preserves %s status and backend score without rescoring', (rag, label) => {
    const assessment = aggregateFixture({ score: '99.00', rag_status: rag })
    const wrapper = mount(AssetQualitySummaryCard, {
      props: { assetId: 5, assessment, loading: false, error: '' },
    })
    expect(wrapper.findComponent(DataQualitySummaryCard).exists()).toBe(true)
    expect(wrapper.get('[role="progressbar"]').attributes('aria-valuenow')).toBe('99')
    expect(wrapper.get('.data-quality-card__badge').classes()).toContain(
      `data-quality-card__badge--${rag}`,
    )
    expect(wrapper.text()).toContain(label)
    expect(wrapper.text()).toContain('Aggregated from 2 descendant physical assets and this asset')
    expect(wrapper.get('a').attributes('href')).toBe('#assets/5?tab=data-quality')
    expect(wrapper.text()).toContain('100% coverage')
    expect(
      wrapper.findAll('.data-quality-card__metrics strong').map((item) => item.text()),
    ).toEqual(['5', '4', '1', '0'])
  })

  it('distinguishes direct and unknown evidence and reports gaps without a fabricated score', () => {
    const assessment = aggregateFixture({
      aggregation_type: 'direct',
      score: null,
      rag_status: 'unknown',
      coverage: '0',
      error_checks: 1,
      missing_checks: 4,
    })
    const wrapper = mount(AssetQualitySummaryCard, {
      props: { assetId: 5, assessment, loading: false, error: '' },
    })
    expect(wrapper.text()).toContain('Based on checks on this asset')
    expect(wrapper.get('.data-quality-card__badge').text()).toBe('Not assessed')
    expect(wrapper.find('.data-quality-card__score > strong').exists()).toBe(false)
    expect(wrapper.text()).toContain('1 errors · 4 missing/stale results')
    expect(wrapper.find('[role="progressbar"]').exists()).toBe(false)
    expect(wrapper.findAll('.data-quality-card__metrics strong')[0].text()).toBe('5')
  })

  it('supports independent loading and retry feedback', async () => {
    const wrapper = mount(AssetQualitySummaryCard, {
      props: { assetId: 5, assessment: null, loading: true, error: '' },
    })
    expect(wrapper.get('[role="status"]').text()).toContain('Loading quality')
    await wrapper.setProps({ loading: false, error: 'Unavailable' })
    expect(wrapper.get('[role="alert"]').text()).toContain('Unavailable')
    await wrapper.get('button').trigger('click')
    expect(wrapper.emitted('retry')).toHaveLength(1)
  })

  it('keeps Product presentation and its details dialog on the same shared component', async () => {
    const value = aggregateFixture()
    const wrapper = mount(DataProductQualityCard, {
      props: {
        assessment: {
          ...value,
          product_id: 1,
          total_assets: 3,
          assets_with_valid_assessments: 2,
          assets_without_assessments: 1,
          assets_with_unknown_assessments: 0,
          asset_coverage: '66.67',
          assessed_at: null,
          assets: [],
          contributing_assets: [],
          unknown_assets: [],
        },
        loading: false,
        error: '',
      },
    })
    expect(wrapper.findComponent(DataQualitySummaryCard).exists()).toBe(true)
    expect(wrapper.text()).toContain('2 of 3 Assets assessed')
    await wrapper.get('.data-quality-card__link').trigger('click')
    await flushAsyncViews()
    expect(wrapper.get('dialog').attributes('open')).toBeDefined()
    expect(wrapper.get('dialog').text()).toContain('Data Product')
  })

  it('explains direct versus descendant evidence with paginated contributor links', async () => {
    const assessment = aggregateFixture({ contributing_assets: 25 })
    const wrapper = mount(AssetQualityHierarchySummary, {
      props: { assetId: 5, assessment, loading: false, error: '' },
    })

    expect(wrapper.text()).toContain("This asset's own quality score is 90%")
    expect(wrapper.text()).toContain(
      'Of 5 active checks on this asset, 4 passed, 1 raised a warning and 0 failed.',
    )
    expect(wrapper.text()).toContain('Pass = 100, Warn = 50, Fail = 0')
    expect(wrapper.text()).toContain("each check's points multiplied by its weight")
    expect(wrapper.text()).toContain('divide by the total weight of those checks')
    expect(wrapper.text()).toContain('Evidence coverage on this asset is 100%')
    expect(wrapper.text()).toContain('2 descendant assets out of 12 descendants in scope')
    expect(wrapper.text()).toContain('it does not average asset scores')
    expect(wrapper.text()).toContain('persisted score trend remains direct evidence')
    expect(wrapper.text()).toContain(
      'Table checks and execution outcomes include the valid contained scope',
    )
    expect(wrapper.get('a[href="#assets/6?tab=data-quality"]').text()).toBe('Customer identifier')
    await wrapper.get('nav button:last-child').trigger('click')
    expect(wrapper.emitted('page')).toEqual([[10]])
    expect(wrapper.get('nav button:first-child').attributes('disabled')).toBeDefined()
  })

  it('keeps the explanation collapsed by default with a native keyboard-accessible disclosure', () => {
    const wrapper = mount(AssetQualityHierarchySummary, {
      props: { assetId: 5, assessment: aggregateFixture(), loading: false, error: '' },
    })
    const explanation = wrapper.get('details')
    expect(explanation.attributes('open')).toBeUndefined()
    expect(explanation.get('summary').text()).toContain('How is this score calculated?')
    expect(explanation.findAll('h3').map((heading) => heading.text())).toEqual([
      "This asset's results",
      'How the calculation works',
      'What coverage means',
      'Which assets contribute?',
    ])
    expect(explanation.findAll('li')).toHaveLength(3)
    expect(explanation.get('summary').text()).toContain('Hide score explanation')
    expect(wrapper.find('table').exists()).toBe(true)
  })

  it('explains direct-only evidence without treating descendants as assessed', () => {
    const wrapper = mount(AssetQualityHierarchySummary, {
      props: {
        assetId: 5,
        assessment: aggregateFixture({
          aggregation_type: 'direct',
          contributing_descendant_assets: 0,
          descendant_assets: 8,
        }),
        loading: false,
        error: '',
      },
    })
    expect(wrapper.text()).toContain('None of the 8 descendants in scope contribute active checks')
    expect(wrapper.text()).toContain("based only on this asset's checks")
    expect(wrapper.text()).toContain('not the percentage of records that are correct')
    expect(wrapper.text()).toContain('Zero duplicate records can earn a Pass')
  })

  it('explains unavailable scores and partial coverage without inventing evidence', () => {
    const value = aggregateFixture()
    const wrapper = mount(AssetQualityHierarchySummary, {
      props: {
        assetId: 5,
        assessment: {
          ...value,
          direct: { ...value.direct, score: null, coverage: '20.00' },
        },
        loading: false,
        error: '',
      },
    })
    expect(wrapper.text()).toContain(
      'This asset has no score because usable evidence is unavailable',
    )
    expect(wrapper.text()).toContain('Evidence coverage on this asset is 20%')
    expect(wrapper.text()).toContain(
      'Errors and missing or stale results are excluded from the score',
    )
    expect(wrapper.text()).not.toContain("This asset's own quality score is")
  })
})

it('keeps Assets without checks compact without changing Product defaults', async () => {
  // Zero checks conveys no usable assessment; hide counters and all supporting evidence text.
  const assessment = aggregateFixture({
    total_checks: 0,
    passed_checks: 0,
    warned_checks: 0,
    failed_checks: 0,
    score: null,
    coverage: '0',
    rag_status: 'unknown',
  })
  const wrapper = mount(AssetQualitySummaryCard, {
    props: { assetId: 5, assessment, loading: false, error: '' },
  })
  expect(wrapper.get('.data-quality-card__badge').text()).toBe('Not assessed')
  expect(wrapper.find('.data-quality-card__score > strong').exists()).toBe(false)
  expect(wrapper.find('.data-quality-card__metrics').exists()).toBe(false)
  expect(wrapper.find('.data-quality-card__empty').exists()).toBe(false)
  expect(wrapper.find('.data-quality-card__footnote').exists()).toBe(false)
  expect(wrapper.get('a').attributes('href')).toBe('#assets/5?tab=data-quality')
  await wrapper.setProps({ assessment: null })
  expect(wrapper.text()).not.toContain('Quality assessments are unavailable.')
  const shared = mount(DataQualitySummaryCard, {
    props: { assessment, loading: false, error: '', showUnknownMetrics: true },
  })
  // Shared summaries retain a single status label when a numerical result is unavailable.
  expect(shared.get('.data-quality-card__badge').text()).toBe('Not assessed')
  expect(shared.find('.data-quality-card__score > strong').exists()).toBe(false)
  expect(shared.find('.data-quality-card__metrics').exists()).toBe(true)
  expect(shared.text()).toContain('Quality assessments are unavailable.')
})
