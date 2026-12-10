import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import {
  listBusinessRules,
  listRuleManagementDomains,
  deleteBusinessRule,
  type BusinessRulePage,
} from '../../services/businessRules'
import { listDomains } from '../../services/domains'
import { ApiError } from '../../services/auth'
import BusinessRulesOverview from './BusinessRulesOverview.vue'
import { actionDecision, resolveActionDecision } from '../../composables/useActionConfirmation'
import { chooseDomainOptions, chooseSelectOption, flushAsyncViews } from '../../testUtils'

vi.mock('../../services/businessRules', () => ({
  listBusinessRules: vi.fn(),
  listRuleManagementDomains: vi.fn(),
  deleteBusinessRule: vi.fn(),
}))
vi.mock('../../services/domains', () => ({ listDomains: vi.fn() }))

const result = (total = 48, items?: BusinessRulePage['items']): BusinessRulePage => ({
  items: items ?? [
    {
      id: 7,
      rule_key: 'POLICY-DATES',
      version: 3,
      name: 'Policy dates must be consistent',
      code: 'BR-POL-001',
      description: 'End date follows start date.',
      rule_type: 'VALIDATION',
      status: 'published',
      severity: 'high',
      data_domain_id: 2,
      data_domain_name: 'Finance',
      owner_id: null,
      owner_name: null,
      steward_id: null,
      steward_name: null,
      logical_entity_count: 0,
      logical_attribute_count: 2,
      data_quality_check_count: 3,
      created_at: '2026-01-01T00:00:00Z',
      updated_at: '2026-01-01T00:00:00Z',
    },
  ],
  total,
  offset: 0,
  limit: 25,
  summary: { rule_count: total, domain_count: 8, linked_check_rule_count: 31 },
})
let wrapper: ReturnType<typeof mount> | undefined
beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(listRuleManagementDomains).mockResolvedValue([])
  vi.mocked(deleteBusinessRule).mockResolvedValue(undefined)
  window.history.replaceState(null, '', '/#business-rules')
  sessionStorage.clear()
  vi.mocked(listBusinessRules).mockResolvedValue(result())
  vi.mocked(listDomains).mockResolvedValue([
    { id: 2, name: 'Finance', description: 'Accounting', functional_owner_id: 1, icon: null },
  ])
})
afterEach(() => {
  resolveActionDecision(false)
  wrapper?.unmount()
  wrapper = undefined
  vi.useRealTimers()
})
async function open() {
  wrapper = mount(BusinessRulesOverview)
  await flushPromises()
  return wrapper
}

it('starts across all domains and displays latest-version metadata and complete-set totals', async () => {
  const w = await open()
  expect(listBusinessRules).toHaveBeenLastCalledWith(
    expect.objectContaining({
      data_domain_id: undefined,
      has_logical_entities: undefined,
      limit: 25,
    }),
  )
  expect(w.get('#business-rules-title').text()).toBe('Business rules')
  expect(w.text()).toContain('Clear rules. Trusted decisions.')
  expect(w.get('.business-rules__summary').text()).toContain('48 rules')
  expect(w.get('.business-rules__summary').text()).toContain('8 Data Domains')
  expect(w.get('.business-rules__summary').text()).toContain('31 with linked checks')
  expect(w.get('tbody').text()).toContain('· v3')
  expect(w.get('[aria-label="0 linked Logical Entities"]').text()).toContain('0 entities')
  expect(w.get('[aria-label="0 linked Logical Entities"] svg').classes()).toContain(
    'lucide-network',
  )
  expect(w.get('[aria-label="2 linked Logical Attributes"]').text()).toContain('2 attributes')
  // Readers can open the Rule independently of their permission to edit its Domain.
  expect(w.get('a.business-rules__detail-link').attributes('href')).toBe('#business-rules/7')
  expect(w.find('tbody a[href="#domains/2"]').exists()).toBe(true)
  expect(w.text()).toContain(
    'Linked checks indicate implementation or evidence, not a quality score.',
  )
})

it('groups nested Domains and applies only the selected parent or subdomain', async () => {
  // The hierarchy explains governance without expanding a Rule filter to other Domains.
  const base = { description: '', functional_owner_id: 1, icon: null }
  vi.mocked(listDomains).mockResolvedValue([
    { ...base, id: 2, name: 'Finance', parent_domain_id: 1 },
    { ...base, id: 3, name: 'Accounting', parent_domain_id: 2 },
    { ...base, id: 1, name: 'Commercial', parent_domain_id: null },
  ])
  wrapper = mount(BusinessRulesOverview, { attachTo: document.body })
  await flushPromises()
  await wrapper
    .get('#business-rules-domain-filter-trigger')
    .trigger('keydown', { key: 'ArrowDown' })
  await flushAsyncViews()
  const panel = document.getElementById('business-rules-domain-filter-panel')!
  expect(panel.textContent).toContain('Commercial')
  expect(panel.textContent).not.toContain('Finance')
  panel.querySelector<HTMLButtonElement>('[aria-label="Expand Commercial"]')!.click()
  await flushPromises()
  expect(panel.textContent).toContain('Finance')
  expect(panel.textContent).not.toContain('Accounting')
  // Search retains the parent path for a deeply nested Domain.
  const search = panel.querySelector<HTMLInputElement>('input[type="search"]')!
  search.value = 'Accounting'
  search.dispatchEvent(new Event('input', { bubbles: true }))
  await flushPromises()
  expect(panel.textContent).toContain('Commercial')
  expect(panel.textContent).toContain('Finance')
  const accounting = [...panel.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')].find(
    (input) => [...(input.labels ?? [])].some((label) => label.textContent?.includes('Accounting')),
  )!
  accounting.click()
  await flushPromises()
  expect(listBusinessRules).toHaveBeenLastCalledWith(
    expect.objectContaining({ data_domain_id: 3, offset: 0 }),
  )
  expect(window.location.hash).toContain('domain=3')
  await chooseSelectOption(wrapper, 'business-rules-domain-filter', 'Commercial')
  expect(listBusinessRules).toHaveBeenLastCalledWith(expect.objectContaining({ data_domain_id: 1 }))
  await chooseDomainOptions(wrapper, 'business-rules-domain-filter', ['Commercial', 'Accounting'])
  expect(listBusinessRules).toHaveBeenLastCalledWith(
    expect.objectContaining({ data_domain_id: undefined, data_domain_ids: [1, 3] }),
  )
  await chooseSelectOption(wrapper, 'business-rules-domain-filter', 'All domains')
  expect(listBusinessRules).toHaveBeenLastCalledWith(
    expect.objectContaining({ data_domain_id: undefined }),
  )
})

it('retains and clears a restored Domain when Domain options fail to load', async () => {
  // Readers can clear a saved scope even while the independent Domain catalogue is unavailable.
  window.history.replaceState(null, '', '/#business-rules?domain=99')
  vi.mocked(listDomains).mockRejectedValueOnce(new Error('Unavailable'))
  const w = await open()
  expect(w.get('#business-rules-domain-filter-trigger').text()).toContain('Selected domains · 1')
  expect(w.get('.business-rules__domain-error').text()).toContain('could not be loaded')
  await chooseSelectOption(w, 'business-rules-domain-filter', 'All domains')
  expect(listBusinessRules).toHaveBeenLastCalledWith(
    expect.objectContaining({ data_domain_id: undefined }),
  )
})

it('debounces search, applies combined independent filters and resets pagination', async () => {
  const w = await open()
  await w.get('[aria-label="Page 2"]').trigger('click')
  await flushPromises()
  expect(listBusinessRules).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 25 }))
  vi.useFakeTimers()
  await w.get('input[type="search"]').setValue(' dates ')
  await vi.advanceTimersByTimeAsync(249)
  expect(listBusinessRules).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 25 }))
  await vi.advanceTimersByTimeAsync(1)
  await flushPromises()
  await chooseSelectOption(w, 'business-rules-domain-filter', 'Finance')
  await w.get('select[aria-label="Status"]').setValue('draft')
  await w.get('select[aria-label="Data Quality Checks"]').setValue('false')
  await w.get('select[aria-label="Logical Entities"]').setValue('false')
  await w.get('select[aria-label="Logical Attributes"]').setValue('true')
  await flushPromises()
  expect(listBusinessRules).toHaveBeenLastCalledWith(
    expect.objectContaining({
      search: 'dates',
      data_domain_id: 2,
      status: 'draft',
      offset: 0,
      has_data_quality_checks: false,
      has_logical_entities: false,
      has_logical_attributes: true,
    }),
  )
  expect(window.location.hash).toContain('attributes=true')
  const calls = vi.mocked(listBusinessRules).mock.calls.length
  await w.get('.marketplace-filter-panel__heading button').trigger('click')
  await flushPromises()
  expect(vi.mocked(listBusinessRules).mock.calls).toHaveLength(calls + 1)
  expect(listBusinessRules).toHaveBeenLastCalledWith(
    expect.objectContaining({
      search: 'dates',
      data_domain_id: undefined,
      status: undefined,
      offset: 0,
      has_data_quality_checks: undefined,
      has_logical_entities: undefined,
      has_logical_attributes: undefined,
    }),
  )
  expect(new URLSearchParams(window.location.hash.split('?')[1]).get('q')).toBe(' dates ')
})

it.each(['Data Quality Checks', 'Logical Entities', 'Logical Attributes'])(
  'supports Linked and Not linked for %s',
  async (label) => {
    const w = await open()
    const field = {
      'Data Quality Checks': 'has_data_quality_checks',
      'Logical Entities': 'has_logical_entities',
      'Logical Attributes': 'has_logical_attributes',
    }[label]!
    await w.get(`select[aria-label="${label}"]`).setValue('true')
    await flushPromises()
    expect(listBusinessRules).toHaveBeenLastCalledWith(expect.objectContaining({ [field]: true }))
    await w.get(`select[aria-label="${label}"]`).setValue('false')
    await flushPromises()
    expect(listBusinessRules).toHaveBeenLastCalledWith(expect.objectContaining({ [field]: false }))
  },
)

it('restores bounded URL filters before the initial request', async () => {
  window.history.replaceState(
    null,
    '',
    '/#business-rules?q=dates&domain=2&status=retired&checks=false&entities=false&attributes=true&offset=25',
  )
  await open()
  expect(listBusinessRules).toHaveBeenCalledTimes(1)
  expect(listBusinessRules).toHaveBeenCalledWith(
    expect.objectContaining({
      search: 'dates',
      data_domain_id: 2,
      status: 'retired',
      offset: 25,
      has_data_quality_checks: false,
      has_logical_entities: false,
      has_logical_attributes: true,
    }),
  )
})

it('hides previous totals while a changed filter is loading', async () => {
  const w = await open()
  let resolve: ((value: BusinessRulePage) => void) | undefined
  vi.mocked(listBusinessRules).mockReturnValueOnce(
    new Promise((complete) => {
      resolve = complete
    }),
  )
  await w.get('select[aria-label="Status"]').setValue('draft')
  expect(w.get('.business-rules__results-heading h2').text()).toBe('Business rules')
  expect(w.find('.business-rules__summary').exists()).toBe(false)
  expect(w.find('tbody').exists()).toBe(false)
  resolve?.(result(1))
  await flushPromises()
  expect(w.get('.business-rules__results-heading h2').text()).toContain('(1)')
})

it('rejects stale responses during the debounce window and after newer responses', async () => {
  let resolve: ((value: BusinessRulePage) => void) | undefined
  vi.mocked(listBusinessRules).mockReturnValueOnce(
    new Promise((r) => {
      resolve = r
    }),
  )
  wrapper = mount(BusinessRulesOverview)
  vi.useFakeTimers()
  await wrapper.get('input[type="search"]').setValue('new')
  resolve?.(result(1, [{ ...result().items[0], name: 'Stale rule' }]))
  await flushPromises()
  expect(wrapper.text()).not.toContain('Stale rule')
  expect(wrapper.text()).toContain('Loading Business Rules')
  await vi.advanceTimersByTimeAsync(250)
  await flushPromises()
  expect(wrapper.text()).toContain('Policy dates must be consistent')
})

it('shows retry without a success-shaped summary, and reset for no matching results', async () => {
  vi.mocked(listBusinessRules).mockRejectedValueOnce(new Error('Network'))
  const w = await open()
  expect(w.get('[role="alert"]').text()).toContain('could not be loaded')
  expect(w.find('.business-rules__summary').exists()).toBe(false)
  await w.get('[role="alert"] button').trigger('click')
  await flushPromises()
  expect(w.find('tbody').exists()).toBe(true)
  vi.mocked(listBusinessRules).mockResolvedValue(result(0, []))
  await w.get('select[aria-label="Status"]').setValue('retired')
  await flushPromises()
  expect(w.text()).toContain('No business rules match your filters')
  expect(w.text()).toContain('Clear all')
})

it('shows an honest empty catalogue and an independent Domain retry', async () => {
  vi.mocked(listBusinessRules).mockResolvedValue(result(0, []))
  vi.mocked(listDomains).mockRejectedValueOnce(new Error('Domains'))
  const w = await open()
  expect(w.text()).toContain('No business rules yet')
  expect(w.get('.business-rules__domain-error').text()).toContain('could not be loaded')
  await w.get('.business-rules__domain-error button').trigger('click')
  await flushPromises()
  expect(w.find('.business-rules__domain-error').exists()).toBe(false)
})

it.each([401, 403])('explains denied catalogue access (%s)', async (status) => {
  vi.mocked(listBusinessRules).mockRejectedValue(new ApiError('Denied', status))
  const w = await open()
  expect(w.get('[role="alert"]').text()).toContain(status === 401 ? 'Sign in' : 'permission')
})

it('shows create and edit only for assigned domains while retaining discovery choices', async () => {
  vi.mocked(listRuleManagementDomains).mockResolvedValue([{ id: 2, name: 'Finance' }])
  const w = await open()
  expect(w.get('a.business-rules__create').attributes('href')).toBe('#business-rules/create')
  const actions = w.get('tbody td:last-child')
  const edit = actions.get('button[aria-label="Edit Policy dates must be consistent"]')
  expect(edit.find('svg use').attributes('href')).toContain('#pencil')
  expect(edit.text()).toBe('')
  const remove = actions.get('button[aria-label="Delete Policy dates must be consistent"]')
  expect(remove.find('svg use').attributes('href')).toContain('#trash')
  expect(remove.attributes('disabled')).toBeDefined()
  await edit.trigger('click')
  expect(window.location.hash).toBe('#business-rules/7/edit')
  await chooseSelectOption(w, 'business-rules-domain-filter', 'Finance')
  expect(w.get('a.business-rules__create').attributes('href')).toBe(
    '#business-rules/create?domain=2',
  )
})

it('does not forward an unauthorized discovery filter into the editor', async () => {
  vi.mocked(listRuleManagementDomains).mockResolvedValue([{ id: 3, name: 'Insurance' }])
  const w = await open()
  await chooseSelectOption(w, 'business-rules-domain-filter', 'Finance')
  expect(w.get('a.business-rules__create').attributes('href')).toBe('#business-rules/create')
  expect(w.find('button[aria-label="Edit Policy dates must be consistent"]').exists()).toBe(false)
  expect(w.find('button[aria-label="Delete Policy dates must be consistent"]').exists()).toBe(false)
})

it('confirms draft deletion, supports cancellation and refreshes totals after success', async () => {
  // A trash action does not write until accepted and refreshes the bounded server catalogue.
  vi.mocked(listRuleManagementDomains).mockResolvedValue([{ id: 2, name: 'Finance' }])
  vi.mocked(listBusinessRules).mockResolvedValue(
    result(1, [{ ...result().items[0], status: 'draft', can_delete: true }]),
  )
  const w = await open()
  const remove = w.get('button[aria-label="Delete Policy dates must be consistent"]')
  await remove.trigger('click')
  expect(actionDecision.value?.message).toContain('all its versions and applicability links')
  expect(actionDecision.value?.message).toContain('will not be deleted')
  resolveActionDecision(false)
  await flushPromises()
  expect(deleteBusinessRule).not.toHaveBeenCalled()
  await remove.trigger('click')
  vi.mocked(listBusinessRules).mockResolvedValue(result(0, []))
  resolveActionDecision(true)
  await flushPromises()
  expect(deleteBusinessRule).toHaveBeenCalledExactlyOnceWith(7)
  expect(w.text()).toContain('Deleted Business Rule "Policy dates must be consistent".')
  expect(w.text()).toContain('No business rules yet')
  expect(w.get('.business-rules__summary').text()).toContain('0 rules')
})

it('keeps delete errors visible and disables duplicate writes while deleting', async () => {
  // A failed server command leaves the catalogue row available for a deliberate retry.
  vi.mocked(listRuleManagementDomains).mockResolvedValue([{ id: 2, name: 'Finance' }])
  vi.mocked(listBusinessRules).mockResolvedValue(
    result(1, [{ ...result().items[0], status: 'draft', can_delete: true }]),
  )
  let reject: ((error: Error) => void) | undefined
  vi.mocked(deleteBusinessRule).mockReturnValueOnce(
    new Promise((_, fail) => {
      reject = fail
    }),
  )
  const w = await open()
  await w.get('button[aria-label="Delete Policy dates must be consistent"]').trigger('click')
  resolveActionDecision(true)
  await flushPromises()
  expect(
    w.get('button[aria-label="Deleting Policy dates must be consistent"]').attributes('disabled'),
  ).toBeDefined()
  expect(
    w.get('button[aria-label="Edit Policy dates must be consistent"]').attributes('disabled'),
  ).toBeDefined()
  reject?.(new ApiError('The Rule changed. Reload before deleting.', 409))
  await flushPromises()
  expect(w.get('[role="alert"]').text()).toContain('Reload before deleting')
  expect(w.get('tbody').text()).toContain('Policy dates must be consistent')
  expect(deleteBusinessRule).toHaveBeenCalledTimes(1)
  expect(
    w.get('button[aria-label="Delete Policy dates must be consistent"]').attributes('disabled'),
  ).toBeUndefined()
})

it('returns to the previous page when deletion removes the last result on a page', async () => {
  // Server totals, rather than a local decrement, keep URL pagination valid after deletion.
  vi.mocked(listRuleManagementDomains).mockResolvedValue([{ id: 2, name: 'Finance' }])
  vi.mocked(listBusinessRules).mockResolvedValue(
    result(26, [{ ...result().items[0], status: 'draft', can_delete: true }]),
  )
  const w = await open()
  await w.get('[aria-label="Page 2"]').trigger('click')
  await flushPromises()
  vi.mocked(listBusinessRules).mockResolvedValue(result(25))
  await w.get('button[aria-label="Delete Policy dates must be consistent"]').trigger('click')
  resolveActionDecision(true)
  await flushPromises()
  expect(listBusinessRules).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 0 }))
  expect(window.location.hash).not.toContain('offset=25')
})
