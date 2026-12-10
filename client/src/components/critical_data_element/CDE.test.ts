import * as classifications from '../../services/classifications'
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
import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import CDEFormDialog from './CDEFormDialog.vue'
import CDEOverview from './CDEOverview.vue'
import CDEDetail from './CDEDetail.vue'
import { chooseSelectOption } from '../../testUtils'
import TagsCard from '../tags/TagsCard.vue'
import CommentsSection from '../comments/CommentsSection.vue'
import * as comments from '../../services/commentsApi'
vi.mock('../../services/commentsApi', async (original) => ({
  ...(await original<typeof import('../../services/commentsApi')>()),
  // CDE discussions keep their own identity and use the same checked comments contract as other entities.
  listComments: vi.fn(async () => ({
    items: [],
    total: 0,
    comment_count: 0,
    can_post: true,
    viewer_id: 4,
    viewer_name: 'Reviewer',
  })),
}))
import * as tags from '../../services/tags'
import * as api from '../../services/criticalDataElements'
import { ApiError, getUserIdentities } from '../../services/auth'
import { listDomains } from '../../services/domains'
import { getBusinessTerm } from '../../services/businessTerms'
vi.mock('../../services/criticalDataElements', async (original) => ({
  ...(await original<typeof import('../../services/criticalDataElements')>()),
  createCDE: vi.fn(),
  updateCDE: vi.fn(),
  listCDEs: vi.fn(),
  getCDE: vi.fn(),
  getCDEOptions: vi.fn(),
  getCDEPermissions: vi.fn(),
  getCDEStatistics: vi.fn(),
  getCDEAssets: vi.fn(),
  transitionCDE: vi.fn(),
  searchCDETerms: vi.fn(),
}))
vi.mock('../../services/tags', async (original) => ({
  ...(await original<typeof import('../../services/tags')>()),
  getEntityTags: vi.fn(),
  getTagPermissions: vi.fn(),
}))
vi.mock('../../services/auth', async (original) => ({
  ...(await original<typeof import('../../services/auth')>()),
  getUserIdentities: vi.fn(),
}))
vi.mock('../../services/domains', () => ({ listDomains: vi.fn() }))
vi.mock('../../services/businessTerms', () => ({ getBusinessTerm: vi.fn() }))
const row: api.CDE = {
  id: 1,
  business_term_id: 2,
  business_term: { id: 2, name: 'Policy Number' },
  data_domain_id: 3,
  data_domain: { id: 3, name: 'Customer' },
  scope: 'DOMAIN',
  is_enterprise: false,
  criticality: 'HIGH',
  status: 'PROPOSED',
  justification: 'Reporting depends on reliable identifiers.',
  business_impact: null,
  owner_id: null,
  steward_id: null,
  approved_by: null,
  approved_at: null,
  retired_by: null,
  retired_at: null,
  review_date: null,
  created_by: 4,
  row_version: 1,
  created_at: '2026-10-01T00:00:00Z',
  updated_at: '2026-10-01T00:00:00Z',
}
const options = { enterprise: true, domains: [{ id: 3, name: 'Customer' }] }
const wrappers: { unmount: () => void }[] = []
function track<T extends { unmount: () => void }>(wrapper: T): T {
  /* Restore dialog focus and state between cases. */ wrappers.push(wrapper)
  return wrapper
}
beforeEach(() => {
  // Every fixture starts with authoritative server permissions and an isolated URL.
  vi.clearAllMocks()
  vi.mocked(tags.getEntityTags).mockResolvedValue([])
  vi.mocked(tags.getTagPermissions).mockResolvedValue({ can_assign: false, contexts: [] })
  window.history.replaceState(null, '', '#critical-data-elements')
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    value() {
      this.setAttribute('open', '')
    },
  })
  Object.defineProperty(HTMLDialogElement.prototype, 'close', {
    configurable: true,
    value() {
      this.removeAttribute('open')
    },
  })
  vi.mocked(api.listCDEs).mockResolvedValue({ items: [row], total: 11, offset: 0, limit: 10 })
  vi.mocked(api.getCDE).mockResolvedValue(row)
  vi.mocked(api.getCDEOptions).mockResolvedValue(options)
  vi.mocked(api.getCDEStatistics).mockResolvedValue({
    total: 11,
    enterprise: 2,
    domain: 9,
    due_for_review: 1,
  })
  vi.mocked(api.getCDEPermissions).mockResolvedValue({
    edit: true,
    approve: true,
    retire: true,
    reactivate: false,
  })
  vi.mocked(api.getCDEAssets).mockResolvedValue([])
  vi.mocked(api.createCDE).mockResolvedValue(row)
  vi.mocked(api.updateCDE).mockResolvedValue(row)
  vi.mocked(api.transitionCDE).mockResolvedValue({ ...row, status: 'APPROVED' })
  vi.mocked(getUserIdentities).mockResolvedValue([])
  vi.mocked(listDomains).mockResolvedValue([])
  vi.mocked(getBusinessTerm).mockResolvedValue({
    id: 2,
    definition: 'A governed policy identifier.',
  } as Awaited<ReturnType<typeof getBusinessTerm>>)
})
afterEach(() => {
  /* No pending timers or modal locks leak into subsequent features. */ wrappers
    .splice(0)
    .forEach((w) => w.unmount())
  vi.useRealTimers()
})
async function form() {
  // Required business identity and domain must be selected before a new proposal is valid.
  const w = track(mount(CDEFormDialog, { props: { options }, attachTo: document.body }))
  w.findAllComponents({ name: 'AppSelect' })
    .find((c) => c.props('id') === 'cde-term')!
    .vm.$emit('update:modelValue', 2)
  w.findAllComponents({ name: 'AppSelect' })
    .find((c) => c.props('id') === 'cde-domain')!
    .vm.$emit('update:modelValue', 3)
  await w.get('#cde-justification').setValue('Reliable data supports customer decisions.')
  return w
}
describe('CDE designation dialog', () => {
  it('requires term, domain and nonblank justification', async () => {
    const w = track(mount(CDEFormDialog, { props: { options } }))
    // A designation dialog must retain its own identity even when using the shared dialog shell.
    expect(w.get('[data-entity-type="critical_data_element"]').attributes('data-entity-icon')).toBe(
      'shield-check',
    )
    expect(w.find('[data-entity-type="tag"]').exists()).toBe(false)
    expect(w.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    await w.get('form').trigger('submit')
    expect(api.createCDE).not.toHaveBeenCalled()
  })
  it('creates a domain proposal with no lifecycle fields', async () => {
    const w = await form()
    await w.get('form').trigger('submit')
    await flushPromises()
    expect(api.createCDE).toHaveBeenCalledWith(
      expect.objectContaining({ business_term_id: 2, data_domain_id: 3 }),
    )
    expect(vi.mocked(api.createCDE).mock.calls[0][0]).not.toHaveProperty('status')
    expect(w.emitted('saved')).toHaveLength(1)
  })
  it('sends null for enterprise and hides domain selection', async () => {
    const w = await form()
    await w.get('input[value="enterprise"]').setValue()
    await w.get('form').trigger('submit')
    await flushPromises()
    expect(api.createCDE).toHaveBeenCalledWith(expect.objectContaining({ data_domain_id: null }))
    expect(w.find('#cde-domain').exists()).toBe(false)
  })
  it('disables enterprise without backend authority', async () => {
    const w = track(mount(CDEFormDialog, { props: { options: { ...options, enterprise: false } } }))
    expect(w.get('input[value="enterprise"]').attributes('disabled')).toBeDefined()
  })
  it('keeps Term and scope immutable when editing', async () => {
    const w = track(mount(CDEFormDialog, { props: { options, row } }))
    expect(w.find('#cde-term').exists()).toBe(false)
    expect(w.find('input[type="radio"]').exists()).toBe(false)
    await w.get('form').trigger('submit')
    await flushPromises()
    expect(api.updateCDE).toHaveBeenCalledWith(
      row,
      expect.not.objectContaining({ business_term_id: 2 }),
    )
    expect(api.createCDE).not.toHaveBeenCalled()
  })
  it.each([409, 403, 412])('preserves draft on API %s', async (code) => {
    const w = await form()
    vi.mocked(api.createCDE).mockRejectedValueOnce(
      new ApiError('Please review this designation.', code),
    )
    await w.get('form').trigger('submit')
    await flushPromises()
    expect(w.get('[role="alert"]').text()).toContain('Please review')
    expect((w.get('#cde-justification').element as HTMLTextAreaElement).value).toContain(
      'Reliable data',
    )
    expect(w.emitted('saved')).toBeUndefined()
  })
  it('shows server field validation', async () => {
    const w = await form()
    vi.mocked(api.createCDE).mockRejectedValueOnce(
      new api.CDEValidationError('Check fields', { justification: 'Too short' }),
    )
    await w.get('form').trigger('submit')
    await flushPromises()
    expect(w.text()).toContain('Too short')
  })
})
describe('CDE catalogue and detail', () => {
  it('filters an exact child Domain through the shared tree and clears it', async () => {
    vi.useFakeTimers()
    // A parent is navigation context, not an implicit expansion of this single-Domain query.
    vi.mocked(listDomains).mockResolvedValue([
      { id: 10, name: 'International', description: '', functional_owner_id: 1, icon: null },
      {
        id: 11,
        name: 'Belgium',
        parent_domain_id: 10,
        description: '',
        functional_owner_id: 1,
        icon: null,
      },
    ])
    const w = track(mount(CDEOverview))
    await flushPromises()
    await chooseSelectOption(w, 'filter-domain', 'Belgium')
    await vi.advanceTimersByTimeAsync(250)
    expect(vi.mocked(api.listCDEs).mock.lastCall?.[0]?.get('data_domain_id')).toBe('11')
    await chooseSelectOption(w, 'filter-domain', 'All domains')
    await vi.advanceTimersByTimeAsync(250)
    expect(vi.mocked(api.listCDEs).mock.lastCall?.[0]?.has('data_domain_id')).toBe(false)
  })

  it('keeps the browse hero compact and places search in the filter panel', async () => {
    // Search belongs with catalogue filters while the designation action stays in the hero.
    const w = track(mount(CDEOverview))
    await flushPromises()
    expect(w.getComponent({ name: 'MarketplacePage' }).props()).toMatchObject({
      background: 'image',
      breadcrumbRoute: 'critical-data-elements',
    })
    const hero = w.getComponent({ name: 'EntityHero' })
    expect(hero.props()).toMatchObject({
      family: 'critical-data-element',
      bleed: true,
      size: 'compact',
    })
    expect(hero.getComponent({ name: 'AppBreadcrumb' }).props('placement')).toBe('integrated')
    expect(hero.get('#cde-overview-title').text()).toBe('Critical data elements')
    expect(hero.get('.marketplace-brand-statement').text().replace(/\s+/g, ' ')).toBe(
      'Discover trusted data',
    )
    expect(hero.text()).toContain('Designate CDE')
    expect(hero.find('#cde-search').exists()).toBe(false)
    expect(w.findAll('#cde-search')).toHaveLength(1)
    expect(
      w.get('.cde-filters .marketplace-filter-panel__search #cde-search').attributes('type'),
    ).toBe('search')
    const domains = w.findAll('.cde-stat').find((card) => card.text().includes('Domain CDEs'))!
    expect(domains.find('.entity-icon-badge--small .lucide-network').exists()).toBe(true)
    expect(domains.find('.lucide-layers').exists()).toBe(false)
    // Totals stay visible with results while governance help describes the scope controls.
    const results = w.get('.cde-results-card')
    expect(results.get('dl[aria-label="CDE catalogue totals"]').findAll('dt')).toHaveLength(4)
    expect(results.get('a[href="#classifications"]').text()).toContain('classifications')
    expect(
      w.get('fieldset[aria-describedby="cde-scope-help"]').get('#cde-scope-help').text(),
    ).toContain('governed by administrators')
    expect(w.find('.cde-page > .cde-statistics').exists()).toBe(false)
  })
  it('loads live totals, table and server pagination', async () => {
    const w = track(mount(CDEOverview))
    await flushPromises()
    expect(w.text()).toContain('Policy Number')
    expect(w.text()).toContain('11')
    const next = w.findAll('button').find((b) => b.text() === 'Next')!
    await next.trigger('click')
    await flushPromises()
    expect(
      vi
        .mocked(api.listCDEs)
        .mock.calls[vi.mocked(api.listCDEs).mock.calls.length - 1]?.[0].get('offset'),
    ).toBe('10')
  })
  it('keeps filters and sorting in the URL and request', async () => {
    vi.useFakeTimers()
    const w = track(mount(CDEOverview))
    await flushPromises()
    await w.get('#cde-search').setValue('Policy')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    expect(
      vi
        .mocked(api.listCDEs)
        .mock.calls[vi.mocked(api.listCDEs).mock.calls.length - 1]?.[0].get('search'),
    ).toBe('Policy')
    expect(window.location.hash).toContain('search=Policy')
    // Clearing catalogue refinement preserves the reader's chosen ordering.
    await chooseSelectOption(w, 'cde-sort', 'Business term (Z–A)')
    await w.get('.marketplace-filter-panel__heading button').trigger('click')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    const cleared = vi.mocked(api.listCDEs).mock.calls.slice(-1)[0]?.[0]
    expect(cleared?.get('search')).toBe('Policy')
    expect(cleared?.get('sort')).toBe('name-desc')
  })
  it('shows errors with retry and hides unauthorized creation', async () => {
    vi.mocked(api.getCDEOptions).mockResolvedValue({ enterprise: false, domains: [] })
    vi.mocked(api.listCDEs).mockRejectedValue(new Error('Catalogue unavailable'))
    const w = track(mount(CDEOverview))
    await flushPromises()
    expect(w.get('[role="alert"]').text()).toContain('Catalogue unavailable')
    expect(w.text()).not.toContain('Designate CDE')
  })
  it('shows empty results without fabricated rows', async () => {
    vi.mocked(api.listCDEs).mockResolvedValue({ items: [], total: 0, offset: 0, limit: 10 })
    const w = track(mount(CDEOverview))
    await flushPromises()
    expect(w.text()).toContain('No critical data elements yet')
    expect(w.find('table').exists()).toBe(false)
    // An empty catalogue keeps the hero as the single entry point for designation.
    const designationActions = w
      .findAll('button')
      .filter((button) => button.text() === 'Designate CDE')
    expect(designationActions).toHaveLength(1)
    expect(w.get('.cde-overview__hero').element.contains(designationActions[0].element)).toBe(true)
  })
  it('requires lifecycle confirmation before mutation', async () => {
    const w = track(mount(CDEDetail, { props: { id: 1 } }))
    await flushPromises()
    await w
      .findAll('button')
      .find((b) => b.text() === 'Approve')!
      .trigger('click')
    expect(api.transitionCDE).not.toHaveBeenCalled()
    await w
      .findAll('button')
      .find((b) => b.text() === 'Confirm approve')!
      .trigger('click')
    await flushPromises()
    expect(api.transitionCDE).toHaveBeenCalledWith(row, 'approve')
  })
  it('uses effective permissions for read-only detail', async () => {
    vi.mocked(api.getCDEPermissions).mockResolvedValue({
      edit: false,
      approve: false,
      retire: false,
      reactivate: false,
    })
    const w = track(mount(CDEDetail, { props: { id: 1 } }))
    await flushPromises()
    expect(w.text()).toContain('Business term definition')
    expect(w.text()).not.toContain('Edit CDE')
    expect(w.findAll('button').some((b) => ['Approve', 'Retire'].includes(b.text()))).toBe(false)
  })
})

describe('CDE audit regressions', () => {
  it('identifies every catalogue row with the CDE shield and theme rather than the term book', async () => {
    const overview = track(mount(CDEOverview))
    await flushPromises()
    const icon = overview.get('.cde-term-link .entity-icon')
    expect(icon.attributes('data-entity-type')).toBe('critical_data_element')
    expect(icon.find('.lucide-shield-check.entity-icon__glyph').exists()).toBe(true)
    expect(icon.attributes('style')).toContain('var(--entity-critical-data-element-color)')
    expect(overview.find('.cde-term-link .lucide-book-open').exists()).toBe(false)
  })

  it('uses identical status and criticality indicators throughout the CDE journey', async () => {
    // A proposed Medium designation must not become a warning just because its detail is opened.
    const medium = { ...row, criticality: 'MEDIUM' as const }
    vi.mocked(api.listCDEs).mockResolvedValue({ items: [medium], total: 1, offset: 0, limit: 10 })
    vi.mocked(api.getCDE).mockResolvedValue(medium)
    const overview = track(mount(CDEOverview))
    const detail = track(mount(CDEDetail, { props: { id: 1 } }))
    const editor = track(mount(CDEFormDialog, { props: { options, row: medium } }))
    await flushPromises()
    for (const page of [overview, detail, editor]) {
      expect(
        page
          .findAllComponents({ name: 'MarketplaceStatusBadge' })
          .find((badge) => badge.props('label') === 'Proposed')
          ?.props('tone'),
      ).toBe('info')
    }
    for (const page of [overview, detail]) {
      expect(
        page
          .findAllComponents({ name: 'MarketplaceStatusBadge' })
          .find((badge) => badge.props('label') === 'Medium')
          ?.props('tone'),
      ).toBe('neutral')
    }
  })
  it('connects validation feedback to the affected textarea', async () => {
    // Field messages remain discoverable to assistive technology without losing the draft.
    const w = await form()
    vi.mocked(api.createCDE).mockRejectedValueOnce(
      new api.CDEValidationError('Check fields', { justification: 'Reasoning is required' }),
    )
    await w.get('form').trigger('submit')
    await flushPromises()
    expect(w.get('#cde-justification').attributes('aria-describedby')).toBe(
      'cde-justification-error',
    )
    expect(w.get('#cde-justification-error').text()).toContain('Reasoning is required')
  })
  it('Clear all recovers an empty page even when optional filters are already clear', async () => {
    // A stale bookmarked page must have an ordinary in-app recovery path.
    window.history.replaceState(null, '', '#critical-data-elements?offset=100')
    const w = track(mount(CDEOverview))
    await flushPromises()
    await w
      .get('.cde-filters')
      .findAll('button')
      .find((b) => b.text() === 'Clear all')!
      .trigger('click')
    await flushPromises()
    expect(vi.mocked(api.listCDEs).mock.lastCall?.[0].get('offset')).toBe('0')
  })
  it.each(['Edit CDE', 'Approve'])(
    'closes %s when navigating to another designation',
    async (label) => {
      // Review context belongs to one identity; it must never follow navigation to another record.
      const w = track(mount(CDEDetail, { props: { id: 1 }, attachTo: document.body }))
      await flushPromises()
      await w
        .findAll('button')
        .find((b) => b.text() === label)!
        .trigger('click')
      expect(w.find('dialog').exists()).toBe(true)
      vi.mocked(api.getCDE).mockResolvedValue({
        ...row,
        id: 2,
        business_term: { id: 2, name: 'Risk Exposure' },
      })
      await w.setProps({ id: 2 })
      await flushPromises()
      expect(w.find('dialog').exists()).toBe(false)
      expect(w.get('h1').text()).toBe('Risk Exposure')
      expect(api.transitionCDE).not.toHaveBeenCalled()
    },
  )
  it('does not apply an earlier lifecycle result to the newly opened detail', async () => {
    // Completing a previously submitted decision cannot refresh or announce success on a different CDE.
    let finish!: (value: api.CDE) => void
    vi.mocked(api.transitionCDE).mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve
      }),
    )
    const w = track(mount(CDEDetail, { props: { id: 1 } }))
    await flushPromises()
    await w
      .findAll('button')
      .find((b) => b.text() === 'Approve')!
      .trigger('click')
    await w
      .findAll('button')
      .find((b) => b.text() === 'Confirm approve')!
      .trigger('click')
    vi.mocked(api.getCDE).mockResolvedValue({ ...row, id: 2 })
    await w.setProps({ id: 2 })
    await flushPromises()
    finish({ ...row, status: 'APPROVED' })
    await flushPromises()
    expect(api.getCDE).toHaveBeenCalledTimes(2)
    expect(w.text()).not.toContain('Governance status updated.')
  })
})

it('places shared CDE Tags below Ownership using authoritative assignment permissions', async () => {
  // The designation owns its tags; editing its Business Term does not substitute for this decision.
  const wrapper = track(mount(CDEDetail, { props: { id: row.id } }))
  await flushPromises()
  expect(wrapper.findComponent(TagsCard).props()).toEqual({
    entityType: 'critical_data_element',
    entityId: row.id,
    entityName: row.business_term.name,
  })
  expect(tags.getTagPermissions).toHaveBeenCalledWith(
    'critical_data_element',
    row.id,
    expect.any(AbortSignal),
  )
  expect(wrapper.find('aside.cde-stack').text().indexOf('Ownership')).toBeLessThan(
    wrapper.find('aside.cde-stack').text().indexOf('Tags'),
  )
  expect(wrapper.find('.tags-card').text()).toContain('No tags assigned')
  expect(wrapper.find('.tags-card').text()).not.toContain('Manage tags')
})

it('keeps CDE criticality independent from confidentiality and reuses the shared card', async () => {
  // An important designation can have Internal confidentiality; criticality does not replace its label.
  vi.mocked(classifications.getEffectiveClassifications).mockResolvedValueOnce([
    {
      target_type: 'CRITICAL_DATA_ELEMENT',
      target_id: 1,
      direct_classification: { code: 'INTERNAL', rank: 2 },
      direct_assignment_id: 9,
      effective_classification: { code: 'INTERNAL', rank: 2 },
      is_inherited: false,
      inherited_from: [],
    },
  ])
  const detail = track(mount(CDEDetail, { props: { id: 1, currentUserIsAdmin: true } }))
  await flushPromises()
  expect(detail.find('.classification-card [data-classification="INTERNAL"]').exists()).toBe(true)
  expect(detail.text()).toContain('High')
  expect(detail.find('.classification-card').text()).toContain('Criticality is separate')
  expect(detail.find('.classification-card button').text()).toBe('Manage classification')
  expect(detail.findComponent(CommentsSection).props()).toEqual({
    entityType: 'critical_data_element',
    entityId: row.id,
    title: 'Comments',
    composerPlaceholder: 'Share a question or observation...',
    anonymousActionLabel: 'Add comment',
  })
  expect(comments.listComments).toHaveBeenCalledWith(
    'critical_data_element',
    row.id,
    0,
    expect.any(AbortSignal),
  )
})
