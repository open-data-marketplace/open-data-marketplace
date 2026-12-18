import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import RuleLinkSelector from './RuleLinkSelector.vue'
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue'
import { lookupRuleLinks } from '../../services/businessRules'
vi.mock('../../services/businessRules', () => ({ lookupRuleLinks: vi.fn() }))
let wrapper: ReturnType<typeof mount> | undefined
beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(lookupRuleLinks).mockImplementation(async (_kind, search, offset) => ({
    items: [{ id: offset + 1, name: search || `Entity ${offset + 1}`, context: 'Policy model' }],
    total: 50,
    offset,
    limit: 25,
  }))
})
afterEach(() => {
  wrapper?.unmount()
  vi.useRealTimers()
})
async function open() {
  wrapper = mount(RuleLinkSelector, {
    props: { kind: 'entities', selected: [] },
    global: {
      stubs: { MarketplaceDialog: { template: '<div><slot/><slot name="footer"/></div>' } },
    },
  })
  await flushPromises()
  return wrapper
}
it('retains pending selections across pages, prevents duplicates and applies only on confirmation', async () => {
  const w = await open()
  await w.get('input[type=checkbox]').setValue(true)
  await w
    .findAll('button')
    .find((b) => b.text() === 'Next')!
    .trigger('click')
  await flushPromises()
  await w.get('input[type=checkbox]').setValue(true)
  await w
    .findAll('button')
    .find((b) => b.text() === 'Previous')!
    .trigger('click')
  await flushPromises()
  expect((w.get('input[type=checkbox]').element as HTMLInputElement).checked).toBe(true)
  await w.get('input[type=checkbox]').setValue(true)
  expect(w.text()).toContain('2 selected')
  expect(w.emitted('apply')).toBeUndefined()
  await w
    .findAll('button')
    .find((b) => b.text() === 'Add 2 entities')!
    .trigger('click')
  expect(w.emitted('apply')?.[0]?.[0]).toEqual([
    expect.objectContaining({ id: 1 }),
    expect.objectContaining({ id: 26 }),
  ])
})
it('cancel discards pending changes without emitting a replacement set', async () => {
  const w = await open()
  await w.get('input[type=checkbox]').setValue(true)
  await w
    .findAll('button')
    .find((b) => b.text() === 'Cancel')!
    .trigger('click')
  expect(w.emitted('close')).toHaveLength(1)
  expect(w.emitted('apply')).toBeUndefined()
})
it.each(['entities', 'attributes', 'checks'] as const)(
  'uses the shared accessible search field for %s',
  async (kind) => {
    // All relationship kinds keep the same search affordance and endpoint length limit.
    const w = await open()
    await w.setProps({ kind })
    const search = w.getComponent(MarketplaceSearchField)
    expect(search.props('compact')).toBe(true)
    expect(search.props('label')).toBe('Search names or context')
    expect(search.get('input').attributes('id')).toBe(`rule-picker-${kind}-search`)
    expect(search.get('input').attributes('maxlength')).toBe('255')
    expect(search.find('.icon').exists()).toBe(true)
  },
)
it('debounces searches without losing earlier pending selections', async () => {
  const w = await open()
  await w.get('input[type=checkbox]').setValue(true)
  vi.useFakeTimers()
  await w.get('input[type=search]').setValue('Customer')
  await vi.advanceTimersByTimeAsync(250)
  await flushPromises()
  expect(lookupRuleLinks).toHaveBeenLastCalledWith(
    'entities',
    'Customer',
    0,
    expect.any(AbortSignal),
  )
  expect(w.text()).toContain('1 selected')
})

it('clears choices hidden by search and allows applying an empty set', async () => {
  // Clear removes every pending relationship, including results outside the current search.
  const w = await open()
  await w.get('input[type=checkbox]').setValue(true)
  vi.useFakeTimers()
  await w.get('input[type=search]').setValue('Customer')
  await vi.advanceTimersByTimeAsync(250)
  await flushPromises()
  await w
    .findAll('button')
    .find((b) => b.text() === 'Clear')!
    .trigger('click')
  expect(w.text()).toContain('0 selected')
  await w
    .findAll('button')
    .find((b) => b.text() === 'Add 0 entities')!
    .trigger('click')
  expect(w.emitted('apply')?.[0]?.[0]).toEqual([])
})
