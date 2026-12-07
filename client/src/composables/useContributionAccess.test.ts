import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, ref } from 'vue'
import { afterEach, expect, it, vi } from 'vitest'
import { getEffectiveCapabilities } from '../services/authorization'
import type { EffectiveCapabilities } from '../services/generated/effective_capabilities'
import { useContributionAccess } from './useContributionAccess'

const permitted: EffectiveCapabilities = { resource_type: 'data_product', edit: true }
const restricted: EffectiveCapabilities = {
  resource_type: 'data_product',
  edit: false,
  contribution_restriction: {
    code: 'DOMAIN_CONTRIBUTION_DISABLED',
    action: 'edit',
    group: 'delivery_consumption',
    domain_id: 3,
    message: 'Delivery & consumption contributions are disabled for this Data Domain.',
  },
}
const Editor = defineComponent({
  setup() {
    // This authoring harness exercises independent draft and permission lifetimes through real DOM events.
    const draft = ref('Original name')
    const domain = ref(3)
    const saved = ref(false)
    const access = useContributionAccess('data_product', () => ({
      resourceId: 7,
      domainId: domain.value,
    }))
    async function save() {
      if (await access.check()) saved.value = true
    }
    return { draft, domain, saved, access, save }
  },
  template:
    '<form @submit.prevent="save"><input aria-label="Name" v-model="draft"><input aria-label="Domain" type="number" v-model="domain"><p role="status">{{access.message.value}}</p><button :disabled="!access.allowed.value">Save</button><output>{{saved}}</output></form>',
})
afterEach(() => vi.useRealTimers())

it('preserves an open draft when settings change and prevents a previously allowed submission', async () => {
  vi.mocked(getEffectiveCapabilities).mockResolvedValue(permitted)
  const page = mount(Editor)
  await flushPromises()
  await page.get('input[aria-label="Name"]').setValue('Unsaved proposal')
  vi.mocked(getEffectiveCapabilities).mockResolvedValue(restricted)
  window.dispatchEvent(new Event('focus'))
  await flushPromises()
  expect(page.get<HTMLInputElement>('input[aria-label="Name"]').element.value).toBe(
    'Unsaved proposal',
  )
  expect(page.get('button').attributes('disabled')).toBeDefined()
  expect(page.get('[role="status"]').text()).toContain('contributions are disabled')
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(page.get('output').text()).toBe('false')
  vi.mocked(getEffectiveCapabilities).mockResolvedValue(permitted)
  window.dispatchEvent(new Event('contributions-changed'))
  await flushPromises()
  expect(page.get('button').attributes('disabled')).toBeUndefined()
  expect(page.get<HTMLInputElement>('input[aria-label="Name"]').element.value).toBe(
    'Unsaved proposal',
  )
  page.unmount()
})

it('checks again at submission and fails closed when the permission service is unavailable', async () => {
  vi.mocked(getEffectiveCapabilities).mockResolvedValue(permitted)
  const page = mount(Editor)
  await flushPromises()
  vi.mocked(getEffectiveCapabilities).mockRejectedValue(new Error('Offline'))
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(page.get('output').text()).toBe('false')
  expect(page.get('[role="status"]').text()).toContain('entered values are kept')
  expect(page.get('button').attributes('disabled')).toBeDefined()
  page.unmount()
})

it('does not reuse the previous destination permission or accept a late response after a move', async () => {
  let finish: ((value: EffectiveCapabilities) => void) | undefined
  vi.mocked(getEffectiveCapabilities).mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve
      }),
  )
  const page = mount(Editor)
  vi.mocked(getEffectiveCapabilities).mockResolvedValue(restricted)
  await page.get('input[aria-label="Domain"]').setValue('4')
  await flushPromises()
  finish?.(permitted)
  await flushPromises()
  expect(page.get('button').attributes('disabled')).toBeDefined()
  expect(getEffectiveCapabilities).toHaveBeenLastCalledWith('data_product', {
    resourceId: 7,
    domainId: 4,
  })
  page.unmount()
})
