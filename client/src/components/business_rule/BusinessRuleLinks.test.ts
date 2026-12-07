import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import {
  getBusinessRule,
  type BusinessRuleDetail,
  type BusinessRuleListItem,
} from '../../services/businessRules'
import BusinessRuleLinks from './BusinessRuleLinks.vue'
vi.mock('../../services/businessRules', () => ({ getBusinessRule: vi.fn() }))
// Different relationship names expose any accidental mixing of the three previews.
const rule: BusinessRuleListItem = {
  id: 7,
  rule_key: 'DATES',
  version: 1,
  name: 'Policy dates',
  code: 'DATES',
  description: null,
  rule_type: 'VALIDATION',
  status: 'published',
  severity: 'medium',
  data_domain_id: 2,
  data_domain_name: 'Insurance',
  owner_id: null,
  owner_name: null,
  steward_id: null,
  steward_name: null,
  logical_entity_count: 1,
  logical_attribute_count: 1,
  data_quality_check_count: 1,
  created_at: '',
  updated_at: '',
}
const detail: BusinessRuleDetail = {
  ...rule,
  previous_version_id: null,
  expression: null,
  expression_language: null,
  change_reason: null,
  data_domain: { id: 2, name: 'Insurance' },
  owner: null,
  steward: null,
  created_by: { id: 1, display_name: 'Author' },
  is_latest_version: true,
  latest_version_id: 7,
  latest_version: 1,
  logical_entities: [
    {
      id: 1,
      name: 'Policy',
      code: 'POL',
      logical_data_model_id: 1,
      logical_data_model_name: 'Insurance model',
    },
  ],
  logical_attributes: [
    {
      id: 2,
      name: 'Start date',
      code: 'START',
      logical_entity_id: 1,
      logical_entity_name: 'Policy',
      logical_data_model_name: 'Insurance model',
    },
  ],
  data_quality_checks: [
    {
      id: 3,
      name: 'Dates in order',
      check_type: 'VALIDATION',
      severity: 'medium',
      status: 'active',
      asset_id: 4,
      asset_name: 'policy_dates',
      source_system_name: 'Policy administration',
    },
  ],
}
let wrapper: ReturnType<typeof mount> | undefined
// Previews live outside the table so overflowing containers cannot clip them.
const body = () => document.querySelector('.popover__body')!
beforeEach(() => {
  // Provide a visible table badge because jsdom does not calculate rendered geometry.
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue(
    new DOMRect(100, 100, 100, 30),
  )
})
afterEach(() => {
  // Release floating surfaces and dismissal handlers between independent scenarios.
  wrapper?.unmount()
  wrapper = undefined
  vi.clearAllMocks()
  vi.restoreAllMocks()
  vi.useRealTimers()
})
it('loads on demand and keeps each relationship kind in a separate cached preview', async () => {
  vi.mocked(getBusinessRule).mockResolvedValue(detail)
  wrapper = mount(BusinessRuleLinks, { props: { rule } })
  expect(getBusinessRule).not.toHaveBeenCalled()
  const triggers = wrapper.findAll('button')
  await triggers[0].trigger('mouseenter')
  await flushPromises()
  expect(body().textContent).toContain('Policy')
  expect(body().textContent).toContain('Insurance model')
  expect(body().textContent).not.toContain('Start date')
  expect(body().textContent).not.toContain('Dates in order')
  await triggers[1].trigger('focus')
  expect(body().textContent).toContain('Start date')
  expect(body().textContent).not.toContain('Dates in order')
  await triggers[2].trigger('click')
  expect(body().textContent).toContain('Dates in order')
  expect(body().textContent).toContain('policy_dates')
  expect(body().textContent).not.toContain('Start date')
  expect(getBusinessRule).toHaveBeenCalledExactlyOnceWith(7)
  document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
  await flushPromises()
  expect(document.querySelector('.popover__body')).toBeNull()
})
it('leaves zero counts static without fetching or showing a preview', async () => {
  wrapper = mount(BusinessRuleLinks, {
    props: {
      rule: {
        ...rule,
        logical_entity_count: 0,
        logical_attribute_count: 0,
        data_quality_check_count: 0,
      },
    },
  })
  expect(wrapper.find('button').exists()).toBe(false)
  for (const badge of wrapper.findAll('.is-zero')) await badge.trigger('mouseenter')
  expect(getBusinessRule).not.toHaveBeenCalled()
  expect(document.querySelector('.popover__body')).toBeNull()
})
it('shows loading, errors, retry and empty results without confusing them', async () => {
  let resolve!: (value: BusinessRuleDetail) => void
  vi.mocked(getBusinessRule)
    .mockRejectedValueOnce(new Error('Unavailable'))
    .mockImplementationOnce(
      () =>
        new Promise((done) => {
          resolve = done
        }),
    )
  wrapper = mount(BusinessRuleLinks, { props: { rule } })
  await wrapper.get('button').trigger('focus')
  await flushPromises()
  expect(body().textContent).toContain('could not be loaded')
  ;(body().querySelector('button') as HTMLButtonElement).click()
  await flushPromises()
  expect(body().textContent).toContain('Loading linked items')
  resolve({ ...detail, logical_entities: [] })
  await flushPromises()
  expect(body().textContent).toContain('No linked items available')
})
it('allows crossing into the preview and dismisses on leave or outside tap', async () => {
  vi.useFakeTimers()
  vi.mocked(getBusinessRule).mockResolvedValue(detail)
  wrapper = mount(BusinessRuleLinks, { props: { rule } })
  await wrapper.get('button').trigger('mouseenter')
  await flushPromises()
  await wrapper.get('button').trigger('mouseleave')
  body().parentElement!.dispatchEvent(new MouseEvent('mouseenter'))
  await vi.advanceTimersByTimeAsync(200)
  expect(document.querySelector('.popover__body')).not.toBeNull()
  body().parentElement!.dispatchEvent(new MouseEvent('mouseleave'))
  await vi.advanceTimersByTimeAsync(200)
  expect(document.querySelector('.popover__body')).toBeNull()
  await wrapper.get('button').trigger('click')
  document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
  await flushPromises()
  expect(document.querySelector('.popover__body')).toBeNull()
})
