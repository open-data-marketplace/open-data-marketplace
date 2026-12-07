import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import SodaCatalogPicker from './SodaCatalogPicker.vue'
import { getSodaTargetCatalogs } from '../../services/sodaMappings'
import { ApiError } from '../../services/auth'

vi.mock('../../services/sodaMappings', () => ({ getSodaTargetCatalogs: vi.fn() }))
const finance = {
  id: 21,
  name: 'finance',
  normalized_name: 'finance',
  locator: 'unity_catalog://corporate/finance',
}
const treasury = {
  id: 22,
  name: 'treasury',
  normalized_name: 'treasury',
  locator: 'unity_catalog://corporate/treasury',
}
const wrappers: ReturnType<typeof open>[] = []
function open() {
  return mount(SodaCatalogPicker, {
    props: {
      target: { source_system_id: 2, name: 'Corporate', catalogs: [] },
      reservations: new Map([['finance', 'Banking']]),
    },
    global: { stubs: { Teleport: true } },
  })
}
beforeEach(() => {
  vi.spyOn(HTMLDialogElement.prototype, 'showModal').mockImplementation(() => {})
  vi.mocked(getSodaTargetCatalogs).mockResolvedValue([finance, treasury])
})
afterEach(() => {
  for (const wrapper of wrappers.splice(0)) wrapper.unmount()
  vi.restoreAllMocks()
})

it('blocks reserved names and only emits the filtered draft on Apply', async () => {
  const wrapper = open()
  wrappers.push(wrapper)
  await flushPromises()
  expect(
    wrapper.get('input[type="checkbox"][disabled]').element.parentElement?.textContent,
  ).toContain('finance')
  const info = wrapper.get('button[aria-label="Why is finance unavailable?"]')
  expect(wrapper.get(`#${info.attributes('aria-describedby')}`).text()).toContain('Banking')
  const button = (label: string) => wrapper.findAll('button').find((item) => item.text() === label)!
  await wrapper.get('input[type="search"]').setValue('treas')
  await wrapper.get('input[type="checkbox"]').setValue(true)
  await wrapper.get('input[type="search"]').setValue('')
  await button('Selected (1)').trigger('click')
  expect(wrapper.findAll('input[type="checkbox"]')).toHaveLength(1)
  await button('Cancel').trigger('click')
  expect(wrapper.emitted('close')).toHaveLength(1)
  expect(wrapper.emitted('apply')).toBeUndefined()
  await button('Apply selection').trigger('click')
  expect(wrapper.emitted('apply')).toEqual([[[treasury]]])
})

it('offers a retry after the registry cannot be loaded', async () => {
  vi.mocked(getSodaTargetCatalogs).mockRejectedValueOnce(new ApiError('Registry unavailable', 503))
  const wrapper = open()
  wrappers.push(wrapper)
  expect(wrapper.get('[role="status"]').text()).toContain('Loading catalogs')
  await flushPromises()
  expect(wrapper.get('[role="alert"]').text()).toContain('Registry unavailable')
  await wrapper.get('[role="alert"] button').trigger('click')
  await flushPromises()
  expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  expect(wrapper.findAll('input[type="checkbox"]')).toHaveLength(2)
})
