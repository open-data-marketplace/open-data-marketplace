import { mount, flushPromises } from '@vue/test-utils'
import { defineComponent, ref } from 'vue'
import { expect, it } from 'vitest'
import { applyBranding, branding } from '../services/branding'
import { usePageIdentity } from './usePageIdentity'
it('updates the browser title without focusing newly loaded headings', async () => {
  // An asynchronous page heading updates the browser title without moving keyboard focus.
  const title = ref('Data products')
  const component = defineComponent({
    setup() {
      const main = ref<HTMLElement | null>(null)
      usePageIdentity(main)
      return { main, title }
    },
    template: '<main ref="main"><h1>{{ title }}</h1><input aria-label="Search" /></main>',
  })
  const wrapper = mount(component, { attachTo: document.body })
  expect(document.title).toBe('Data products | Open Data Marketplace')
  expect(document.activeElement).not.toBe(wrapper.get('h1').element)
  title.value = 'Use cases'
  await flushPromises()
  expect(document.activeElement).toBe(document.body)
  expect(document.title).toBe('Use cases | Open Data Marketplace')
  wrapper.get('input').element.focus()
  title.value = 'Data domains'
  await flushPromises()
  expect(document.activeElement).toBe(wrapper.get('input').element)
  expect(document.title).toBe('Data domains | Open Data Marketplace')
  const previous = branding.value
  try {
    applyBranding({ ...previous, browser_title: 'Acme Catalogue' })
    await flushPromises()
    expect(document.title).toBe('Data domains | Acme Catalogue')
    applyBranding({ ...branding.value, organization_name: 'Acme' })
    await flushPromises()
    expect(document.title).toBe('Data domains | Acme Catalogue')
  } finally {
    wrapper.unmount()
    applyBranding(previous)
  }
})
