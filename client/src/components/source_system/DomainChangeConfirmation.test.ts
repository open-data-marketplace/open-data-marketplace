import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import DomainChangeConfirmation from './DomainChangeConfirmation.vue'
import type { AssetImpact } from '../../services/generated/asset_impact'
vi.mock('../../services/domains', () => ({
  listDomains: vi.fn(async () => [
    { id: 7, name: 'Banking' },
    { id: 2, name: 'Finance' },
  ]),
}))
const wrappers: ReturnType<typeof mount>[] = []
afterEach(() => {
  for (const w of wrappers.splice(0)) w.unmount()
  document.body.innerHTML = ''
})
function setup() {
  // Use the real shared dialog so cancellation, retry and disabled publication remain observable.
  const wrapper = mount(DomainChangeConfirmation, { attachTo: document.body })
  wrappers.push(wrapper)
  return wrapper
}
const row: AssetImpact = {
  id: 1,
  name: 'accounts',
  qualified_name: 'unity_catalog://s/banking/a/accounts',
  current_domain_kind: 'domain',
  current_domain_id: 7,
  new_domain_kind: 'domain',
  new_domain_id: 2,
  reason: 'Catalog rule',
}
it('reviews domains and ownership exceptions, and cancellation never accepts publication', async () => {
  const w = setup(),
    load = vi.fn(async (category: string) => ({
      items: [
        category === 'domain_changes'
          ? row
          : {
              ...row,
              new_domain_id: 7,
              proposed_domain_kind: 'domain',
              proposed_domain_id: 2,
              ownership_exception: 'Explicit Data Domain assignment is preserved',
              data_owner_id: 99,
              data_owner_name: 'Giulia Romano',
            },
      ],
      total: 1,
    }))
  const decision = w.vm.confirm(load, 'Confirm & publish')
  await flushPromises()
  expect(document.body.textContent).toContain('Banking')
  expect(document.body.textContent).toContain('Finance')
  const buttons = () => [...document.querySelectorAll('button')]
  buttons()
    .find((b) => b.textContent?.includes('Ownership exceptions'))!
    .click()
  await flushPromises()
  expect(document.body.textContent).toContain('override retained')
  expect(document.body.textContent).toContain('Giulia Romano')
  buttons()
    .find((b) => b.textContent?.trim() === 'Cancel')!
    .click()
  await expect(decision).resolves.toBe(false)
})
it('fails closed when exception loading fails and retries before enabling confirmation', async () => {
  const w = setup()
  let fail = true
  const load = vi.fn(async (category: string) => {
    if (fail && category === 'ownership_exceptions')
      throw new Error('Ownership evidence unavailable')
    return {
      items: category === 'domain_changes' ? [row] : [],
      total: category === 'domain_changes' ? 1 : 0,
    }
  })
  const decision = w.vm.confirm(load, 'Confirm & publish')
  await flushPromises()
  const confirm = [...document.querySelectorAll('button')].find(
    (b) => b.textContent?.trim() === 'Confirm & publish',
  )!
  expect(confirm.disabled).toBe(true)
  expect(document.body.textContent).toContain('Ownership evidence unavailable')
  fail = false
  ;[...document.querySelectorAll('button')]
    .find((b) => b.textContent?.includes('Retry impact review'))!
    .click()
  await flushPromises()
  expect(confirm.disabled).toBe(false)
  confirm.click()
  await expect(decision).resolves.toBe(true)
})
it('publishes without an extra confirmation when there is no transfer or exception', async () => {
  const w = setup()
  const decision = w.vm.confirm(async () => ({ items: [], total: 0 }), 'Publish')
  await flushPromises()
  await expect(decision).resolves.toBe(true)
})
it('returns to the correct previous page after a shorter final page', async () => {
  const w = setup()
  const load = vi.fn(async (category: string, offset: number) => ({
    items:
      category === 'domain_changes'
        ? offset
          ? [{ ...row, id: 3 }]
          : [row, { ...row, id: 2 }]
        : [],
    total: category === 'domain_changes' ? 3 : 0,
  }))
  const decision = w.vm.confirm(load, 'Publish')
  await flushPromises()
  ;[...document.querySelectorAll('button')]
    .find((b) => b.textContent?.includes('Next assets'))!
    .click()
  await flushPromises()
  ;[...document.querySelectorAll('button')]
    .find((b) => b.textContent?.includes('Previous assets'))!
    .click()
  await flushPromises()
  expect(load).toHaveBeenLastCalledWith('domain_changes', 0)
  w.unmount()
  await nextTick()
  await expect(decision).resolves.toBe(false)
  wrappers.pop()
})
