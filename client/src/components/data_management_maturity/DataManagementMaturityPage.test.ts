import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../../services/auth'
import type { Domain } from '../../services/domains'
import type { Attribution } from '../../services/generated/attribution'
import type { DrilldownPage } from '../../services/generated/drilldown_page'
import type { KPIDefinition } from '../../services/generated/kpidefinition'
import type { Metric } from '../../services/generated/metric'
import type { Overview } from '../../services/generated/overview'
import type { CoverageOverview } from '../../services/generated/coverage_overview'
import DataManagementMaturityPage from './DataManagementMaturityPage.vue'
import {
  getMaturityOverview,
  getMaturityRecords,
  getCoverageOverview,
  getCoverageRecords,
  getCoverageParentAssets,
} from '../../services/dataManagementMaturity'
import { listDomains } from '../../services/domains'

vi.mock('../../services/dataManagementMaturity', () => ({
  getMaturityOverview: vi.fn(),
  getCoverageOverview: vi.fn(),
  getCoverageRecords: vi.fn(),
  getCoverageParentAssets: vi.fn(),
  getMaturityRecords: vi.fn(),
}))
vi.mock('../../services/domains', () => ({ listDomains: vi.fn() }))

const keys: KPIDefinition['key'][] = [
  'use_cases_without_meaningful_business_value',
  'data_products_without_consuming_use_cases',
  'data_assets_without_description',
  'data_assets_without_effective_data_owner',
  'data_products_without_business_terms',
  'approved_cdes',
]
const labels = [
  'Active Use Cases without meaningful Business Values',
  'Published Data Products without current contracted Use Cases',
  'Data Assets without a description',
  'Data Assets without an effective Data Owner',
  'Published Data Products without linked Business Terms',
  'Approved Critical Data Elements',
]
const definitions: KPIDefinition[] = keys.map((key, index) => ({
  key,
  definition_version: '1.0.0',
  label: labels[index] ?? key,
  description: 'Current completeness measure.',
  entity_type: [
    'use_case',
    'data_product',
    'data_asset',
    'data_asset',
    'data_product',
    'critical_data_element',
  ][index],
  classification: key === 'approved_cdes' ? 'progress' : 'gap',
  desired_direction: key === 'approved_cdes' ? 'higher_is_better' : 'lower_is_better',
  numerator_explanation: 'Records included in the numerator.',
  denominator_explanation: 'Eligible records in the population.',
  domain_attribution: 'Directly attributed to a Data Domain.',
  caveats: ['This is a current-state measure.'],
  drilldown_supported: true,
}))

function metric(kpiKey: KPIDefinition['key'], numerator: number, denominator: number): Metric {
  const percentage = denominator ? Math.round((1000 * numerator) / denominator) / 10 : null
  return {
    kpi_key: kpiKey,
    definition_version: '1.0.0',
    numerator,
    denominator,
    percentage,
    percentage_status: denominator ? 'available' : 'not_applicable',
  }
}
function attribution(kind: Attribution['kind'], id?: number, name?: string): Attribution {
  return {
    kind,
    ...(id === undefined ? {} : { domain_id: id }),
    ...(name === undefined ? {} : { domain_name: name }),
    parent_domain_id: null,
    parent_domain_name: null,
  }
}
function makeOverview(requestedDomainIds: number[] = []): Overview {
  return {
    definitions,
    summary: [
      metric(keys[0], 18, 96),
      metric(keys[1], 12, 64),
      metric(keys[2], 146, 1240),
      metric(keys[3], 38, 1240),
      metric(keys[4], 24, 64),
      metric(keys[5], 0, 0),
    ],
    rows: [
      {
        attribution: attribution('domain', 10, 'Customer'),
        metrics: [
          metric(keys[0], 6, 32),
          metric(keys[1], 4, 20),
          metric(keys[2], 48, 300),
          metric(keys[3], 12, 300),
          metric(keys[4], 8, 20),
          metric(keys[5], 0, 0),
        ],
      },
      {
        attribution: attribution('enterprise_shared'),
        metrics: keys.map((key) => metric(key, 0, key === 'approved_cdes' ? 0 : 4)),
      },
      {
        attribution: attribution('unassigned'),
        metrics: keys.map((key) => metric(key, 0, key === 'approved_cdes' ? 0 : 2)),
      },
    ],
    filters: {
      requested_domain_ids: requestedDomainIds,
      resolved_domain_ids: requestedDomainIds,
      domain_scope: 'direct',
      include_enterprise_shared: requestedDomainIds.length === 0,
      include_unassigned: requestedDomainIds.length === 0,
      kpi_keys: keys,
    },
    evaluation: {
      mode: 'current_live',
      evaluation_started_at: '2026-10-27T14:00:00Z',
      evaluation_completed_at: '2026-10-27T14:00:01Z',
      effective_contract_date: '2026-10-27',
      effective_contract_timezone: 'UTC',
      snapshot_isolation: 'REPEATABLE READ',
      drilldown_is_fresh_evaluation: true,
    },
  }
}

function makeCoverageOverview(): CoverageOverview {
  const keys = [
    'approved_cdes_with_data_quality_coverage_gaps',
    'data_products_with_data_quality_coverage_gaps',
    'source_systems_with_data_quality_coverage_gaps',
    'data_assets_without_active_checks',
  ] as const
  const metrics = keys.map((key) => ({
    key,
    numerator: 2,
    denominator: 10,
    percentage: 20,
    percentage_status: 'available' as const,
    fully_covered: 8,
    partially_covered: key === 'data_assets_without_active_checks' ? 0 : 1,
    uncovered: key === 'data_assets_without_active_checks' ? 2 : 1,
    unmapped: 1,
  }))
  return {
    definitions: keys.map((key) => ({
      key,
      version: '1.0.0',
      label: key,
      entity_type: 'data_asset',
      association_basis: 'Direct links',
      denominator_explanation: 'Mapped records',
      caveat: 'Active checks establish coverage.',
    })),
    summary: metrics,
    rows: [{ attribution: attribution('domain', 10, 'Customer'), metrics }],
    filters: { ...makeOverview().filters, kpi_keys: [...keys] },
    evaluation: makeOverview().evaluation,
    coverage_policy: 'direct_active_check_v1',
  }
}
const customerDomain: Domain = {
  id: 10,
  name: 'Customer',
  description: '',
  functional_owner_id: 1,
  icon: null,
}
const recordsResponse: DrilldownPage = {
  definition: definitions[0],
  population: 'numerator',
  applied_scope: {
    kind: 'summary',
    resolved_domain_ids: [],
    include_enterprise_shared: true,
    include_unassigned: true,
    domain_scope: 'direct',
  },
  metric: metric(keys[0], 18, 96),
  total: 26,
  page: 1,
  page_size: 25,
  records: [
    {
      id: 41,
      display_name: 'Customer onboarding',
      status: 'active',
      attribution: attribution('domain', 10, 'Customer'),
      matches_numerator: true,
      reason_code: 'no_business_values',
      reason: 'No Business Value is linked to this active Use Case.',
      context: null,
    },
  ],
  evaluation: makeOverview().evaluation,
}

async function clickButtonByText(root: ParentNode, label: string) {
  const button = [...root.querySelectorAll('button')].find(
    (candidate) => candidate.textContent?.trim() === label,
  )
  if (!button) throw new Error(`Unable to find button "${label}"`)
  button.click()
  await flushPromises()
}

const originalShowModal = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'showModal')
const originalClose = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'close')
beforeEach(() => {
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.setAttribute('open', '')
    },
  })
  Object.defineProperty(HTMLDialogElement.prototype, 'close', {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.removeAttribute('open')
    },
  })
  vi.mocked(listDomains).mockResolvedValue([customerDomain])
  vi.mocked(getMaturityOverview).mockResolvedValue(makeOverview())
  vi.mocked(getCoverageOverview).mockResolvedValue(makeCoverageOverview())
  vi.mocked(getCoverageRecords).mockResolvedValue({
    key: 'approved_cdes_with_data_quality_coverage_gaps',
    classification: null,
    total: 1,
    page: 1,
    page_size: 25,
    evaluation: makeOverview().evaluation,
    records: [
      {
        id: 42,
        display_name: 'Fixture designation',
        classification: 'partially_covered',
        linked_assets: 2,
        covered_assets: 1,
        uncovered_assets: 1,
        attribution: attribution('domain', 10, 'Customer'),
      },
    ],
  })
  vi.mocked(getCoverageParentAssets).mockResolvedValue({
    key: 'approved_cdes_with_data_quality_coverage_gaps',
    parent_id: 42,
    total: 1,
    page: 1,
    page_size: 25,
    evaluation: makeOverview().evaluation,
    records: [
      {
        id: 9,
        display_name: 'Uncovered Asset',
        covered: false,
        attribution: attribution('domain', 10, 'Customer'),
      },
    ],
  })
  vi.mocked(getMaturityRecords).mockResolvedValue(recordsResponse)
})
afterEach(() => {
  if (originalShowModal)
    Object.defineProperty(HTMLDialogElement.prototype, 'showModal', originalShowModal)
  else delete (HTMLDialogElement.prototype as Partial<HTMLDialogElement>).showModal
  if (originalClose) Object.defineProperty(HTMLDialogElement.prototype, 'close', originalClose)
  else delete (HTMLDialogElement.prototype as Partial<HTMLDialogElement>).close
  vi.clearAllMocks()
})

describe('DataManagementMaturityPage', () => {
  it('shares the landing hero geometry with a maturity identity and integrated breadcrumb', async () => {
    const wrapper = mount(DataManagementMaturityPage, { props: { routeQuery: '' } })
    await flushPromises()
    const hero = wrapper.get('.marketplace-page-frame > .entity-hero--bleed')
    expect(hero.attributes('data-hero-family')).toBe('data-management-maturity')
    expect(hero.attributes('data-hero-variant')).toBe('graphical')
    expect(hero.get('.app-breadcrumb--overlay [aria-current="page"]').text()).toBe(
      'Data management maturity',
    )
    expect(hero.find('.container.page-header--hero.page-header--browse').exists()).toBe(true)
    expect(hero.get('.marketplace-page-header').attributes('data-header-variant')).toBe('banner')
    const icon = hero.get('.entity-hero-icon')
    expect(icon.classes()).toEqual(
      expect.arrayContaining(['entity-icon', 'entity-icon--soft', 'entity-icon--xl']),
    )
    expect(icon.attributes('data-entity-icon')).toBe('chart-no-axes-combined')
    expect(wrapper.findAll('h1')).toHaveLength(1)
    expect(wrapper.get('#maturity-title').text()).toBe('Data management maturity')
    expect(
      wrapper.get('.maturity-page__content').element.closest('.marketplace-page-frame__content'),
    ).not.toBeNull()
    expect(hero.get('[aria-label="Refresh maturity metrics"]').attributes('type')).toBe('button')
    wrapper.unmount()
  })

  it('clears the dashboard when coverage access is revoked', async () => {
    vi.mocked(getCoverageOverview).mockRejectedValueOnce(new ApiError('Access denied', 403))
    const wrapper = mount(DataManagementMaturityPage, { props: { routeQuery: '' } })
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Access denied')
    expect(wrapper.findAll('.maturity-metric')).toHaveLength(0)
    wrapper.unmount()
  })
  it('switches to Data Quality columns and opens matching coverage evidence', async () => {
    const wrapper = mount(DataManagementMaturityPage, { props: { routeQuery: 'columns=quality' } })
    await flushPromises()
    expect(wrapper.get('.maturity-table').text()).toContain('Assets without active checks')
    expect(wrapper.get('.maturity-table').text()).toContain('Source Systems with gaps')
    await wrapper.get('.maturity-coverage-card__value').trigger('click')
    await flushPromises()
    expect(getCoverageRecords).toHaveBeenCalledWith(
      'approved_cdes_with_data_quality_coverage_gaps',
      expect.objectContaining({ gapsOnly: true, page: 1 }),
      expect.any(AbortSignal),
    )
    expect(wrapper.get('.maturity-coverage-drawer').text()).toContain('Fixture designation')
    wrapper.unmount()
  })
  it('preserves Source System filters across drawer pagination and clears them for new dashboard drills', async () => {
    const query = 'domains=10&drill=data_assets_without_description&drill_source_system=12'
    const wrapper = mount(DataManagementMaturityPage, { props: { routeQuery: query } })
    await flushPromises()
    expect(getMaturityRecords).toHaveBeenLastCalledWith(
      'data_assets_without_description',
      expect.objectContaining({ sourceSystemIds: [12], page: 1 }),
      expect.any(AbortSignal),
    )
    expect(wrapper.get('dialog').text()).toContain('Source System #12')
    await clickButtonByText(wrapper.element, 'Next')
    const paginationRoutes = wrapper.emitted('navigate')!
    expect(String(paginationRoutes[paginationRoutes.length - 1]?.[0])).toContain(
      'drill_source_system=12',
    )
    await wrapper.get('.maturity-metric').trigger('click')
    const nextRoutes = wrapper.emitted('navigate')!
    expect(String(nextRoutes[nextRoutes.length - 1]?.[0])).not.toContain('drill_source_system')
    wrapper.unmount()
  })
  it('renders the live six-KPI contract, direct rows, special buckets, and UTC evaluation time', async () => {
    const wrapper = mount(DataManagementMaturityPage, { props: { routeQuery: '' } })
    await flushPromises()

    expect(wrapper.findAll('.maturity-metric')).toHaveLength(6)
    expect(wrapper.findAll('.maturity-coverage-card')).toHaveLength(3)
    expect(wrapper.get('#asset-coverage-heading').text()).toBe('Asset check coverage')
    expect(wrapper.get('.maturity-page__evaluation').text()).toContain('Oct 27, 2026')
    expect(wrapper.get('.maturity-page__evaluation').text()).toContain('UTC')
    // Evaluation freshness belongs alongside the governance group it describes.
    const groupBar = wrapper.get('.maturity-group-bar')
    expect(groupBar.get('h2').text()).toBe('Governance foundations')
    expect(groupBar.find('.maturity-page__evaluation').exists()).toBe(true)
    expect(wrapper.get('.maturity-table').text()).toContain('Customer')
    expect(wrapper.get('.maturity-table').text()).toContain('Enterprise / shared')
    expect(wrapper.get('.maturity-table').text()).toContain('Unassigned')
    expect(wrapper.get('.maturity-metric:nth-child(6)').text()).toContain('Not applicable')
    expect(
      wrapper.element.querySelector('.maturity-metric:nth-child(6) [role="progressbar"]'),
    ).toBeNull()
    expect(getMaturityOverview).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('persists display mode and definition tab in the hash route', async () => {
    const wrapper = mount(DataManagementMaturityPage, { props: { routeQuery: '' } })
    await flushPromises()
    await wrapper.get('[aria-label="Table display mode"] button:nth-child(2)').trigger('click')
    await wrapper.get('#maturity-definitions-tab').trigger('click')

    const routes = wrapper.emitted('navigate')?.map(([route]) => route)
    expect(routes?.[0]).toContain('display=percentages')
    expect(routes?.[1]).toContain('tab=definitions')
    wrapper.unmount()
  })

  it('applies selected domain scope and defaults special buckets out of a domain-filtered view', async () => {
    const wrapper = mount(DataManagementMaturityPage, { props: { routeQuery: '' } })
    await flushPromises()
    await wrapper.get('.maturity-filter__trigger').trigger('click')
    await wrapper.get('input[type="checkbox"][value="10"]').setValue(true)
    await clickButtonByText(wrapper.element, 'Apply')
    const routes = wrapper.emitted('navigate')
    const route = String(routes?.[routes.length - 1]?.[0])
    expect(route).toContain('domains=10')
    expect(route).toContain('shared=false')
    expect(route).toContain('unassigned=false')

    vi.mocked(getMaturityOverview).mockResolvedValueOnce(makeOverview([10]))
    await wrapper.setProps({ routeQuery: route.split('?')[1] ?? '' })
    await flushPromises()
    expect(getMaturityOverview).toHaveBeenLastCalledWith(
      {
        domainIds: [10],
        domainScope: 'direct',
        includeEnterpriseShared: false,
        includeUnassigned: false,
      },
      expect.any(AbortSignal),
    )
    expect(wrapper.get('.maturity-page__scope-note').text()).toContain('1 selected data domain')
    expect(wrapper.get('.maturity-filter__trigger').text()).toContain('1 domain')
    wrapper.unmount()
  })

  it('opens numerator and denominator populations, paginates on the server, and follows canonical links', async () => {
    const wrapper = mount(DataManagementMaturityPage, { props: { routeQuery: '' } })
    await flushPromises()
    await wrapper.get('.maturity-metric').trigger('click')
    const routes = wrapper.emitted('navigate')
    const drillRoute = String(routes?.[routes.length - 1]?.[0])
    await wrapper.setProps({ routeQuery: drillRoute.split('?')[1] ?? '' })
    await flushPromises()

    expect(getMaturityRecords).toHaveBeenCalledWith(
      keys[0],
      expect.objectContaining({ population: 'numerator', page: 1 }),
      expect.any(AbortSignal),
    )
    expect(wrapper.get('dialog').attributes()).toHaveProperty('open')
    expect(wrapper.get('dialog').text()).toContain('No Business Value is linked')
    expect(wrapper.element.querySelector('a[href="#use-cases/41"]')).not.toBeNull()

    await clickButtonByText(wrapper.element, 'All eligible records')
    const denominatorRoutes = wrapper.emitted('navigate')
    const denominatorRoute = String(denominatorRoutes?.[denominatorRoutes.length - 1]?.[0])
    await wrapper.setProps({ routeQuery: denominatorRoute.split('?')[1] ?? '' })
    await flushPromises()
    expect(getMaturityRecords).toHaveBeenLastCalledWith(
      keys[0],
      expect.objectContaining({ population: 'denominator', page: 1 }),
      expect.any(AbortSignal),
    )

    await clickButtonByText(wrapper.element, 'Next')
    const nextRoutes = wrapper.emitted('navigate')
    const nextRoute = String(nextRoutes?.[nextRoutes.length - 1]?.[0])
    await wrapper.setProps({ routeQuery: nextRoute.split('?')[1] ?? '' })
    await flushPromises()
    expect(getMaturityRecords).toHaveBeenLastCalledWith(
      keys[0],
      expect.objectContaining({ population: 'denominator', page: 2 }),
      expect.any(AbortSignal),
    )

    await wrapper.get('a[href="#use-cases/41"]').trigger('click')
    expect(wrapper.emitted('navigate')?.slice(-1)[0]?.[0]).toBe('use-cases/41')
    wrapper.unmount()
  })

  it('restores route state from browser history and clears metrics after permission loss', async () => {
    const wrapper = mount(DataManagementMaturityPage, { props: { routeQuery: '' } })
    await flushPromises()
    await wrapper.setProps({ routeQuery: 'display=percentages&tab=definitions' })
    expect(wrapper.get('#maturity-definitions-tab').attributes('aria-selected')).toBe('true')

    vi.mocked(getMaturityOverview).mockRejectedValueOnce(new ApiError('Access denied', 403))
    await wrapper.setProps({ routeQuery: 'domains=10' })
    await flushPromises()
    expect(wrapper.get('.maturity-message').text()).toContain('Access denied')
    expect(wrapper.findAll('.maturity-metric')).toHaveLength(0)
    wrapper.unmount()
  })

  it('retries safely after an evaluation error without fabricating metric values', async () => {
    vi.mocked(getMaturityOverview)
      .mockRejectedValueOnce(new ApiError('Evaluation unavailable', 503))
      .mockResolvedValueOnce(makeOverview())
    const wrapper = mount(DataManagementMaturityPage, { props: { routeQuery: '' } })
    await flushPromises()
    expect(wrapper.get('.maturity-message').text()).toContain('Evaluation unavailable')
    expect(wrapper.findAll('.maturity-metric')).toHaveLength(0)

    await clickButtonByText(wrapper.element, 'Retry overview')
    await flushPromises()
    expect(wrapper.findAll('.maturity-metric')).toHaveLength(6)
    wrapper.unmount()
  })

  it('ignores a late response from a superseded domain selection', async () => {
    let resolveInitial: ((value: Overview) => void) | undefined
    let resolveFiltered: ((value: Overview) => void) | undefined
    vi.mocked(getMaturityOverview)
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveInitial = resolve
          }),
      )
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            resolveFiltered = resolve
          }),
      )
    const wrapper = mount(DataManagementMaturityPage, { props: { routeQuery: '' } })
    await flushPromises()
    await wrapper.setProps({ routeQuery: 'domains=10&shared=false&unassigned=false' })
    resolveFiltered?.(makeOverview([10]))
    await flushPromises()
    resolveInitial?.(makeOverview())
    await flushPromises()

    expect(wrapper.get('.maturity-page__scope-note').text()).toContain('1 selected data domain')
    expect(wrapper.get('tfoot').text()).toContain('Selected scope')
    wrapper.unmount()
  })
})
