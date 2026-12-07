import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { BusinessTerm } from '../../services/businessTerms'
import BusinessUsageBadge from './BusinessUsageBadge.vue'

enableAutoUnmount(afterEach)
const term: BusinessTerm = {
  id: 30,
  glossary_id: 20,
  parent_id: null,
  parent: null,
  name: 'Customer',
  definition: 'A business party',
  kind: 'business_object',
  status: 'published',
  business_term_owner_id: 1,
  archived: false,
  current: true,
  version: 1,
  row_version: 1,
  published_revision_id: 10,
  working_revision_id: null,
  created_at: '2026-01-01',
  updated_at: '2026-01-01',
  virtual_reference_usage: {
    collection_count: 3,
    collections: [
      { id: 1, name: 'Banking' },
      { id: 2, name: 'Insurance' },
      { id: 3, name: 'Reporting' },
    ],
  },
}
const render = (value = term) =>
  mount(BusinessUsageBadge, {
    props: { term: value },
    attachTo: document.body,
  })

describe('Business usage badge', () => {
  it.each([
    { ...term, virtual_reference_usage: { collection_count: 0, collections: [] } },
    { ...term, is_imported: true },
    { ...term, referenced_business_concept_id: 22 },
  ])('shows a quiet dash for unused native concepts and imported references', (value) => {
    const wrapper = render(value)
    expect(wrapper.text()).toBe('–')
    expect(wrapper.find('button').exists()).toBe(false)
  })

  it.each(['pointerenter', 'focus', 'click'])(
    'reveals the count, collection links and object summary on %s without row navigation',
    async (event) => {
      const wrapper = render()
      const navigate = vi.fn()
      wrapper.element.parentElement!.addEventListener('click', navigate, { once: true })
      const button = wrapper.get('button')
      expect(button.text()).toBe('3 collections')
      expect(button.attributes('aria-label')).toContain(
        'Customer is imported into 3 other collections',
      )
      await button.trigger(event)
      await flushPromises()
      const panel = document.querySelector<HTMLElement>('.usage-popover')!
      expect(panel.id).toBe(button.attributes('aria-controls'))
      expect(panel.textContent).toContain('Imported into other collections')
      expect(panel.textContent).toContain(
        'This business object is imported into 3 other collections.',
      )
      expect([...panel.querySelectorAll('li')].map((item) => item.textContent?.trim())).toEqual([
        'Banking',
        'Insurance',
        'Reporting',
      ])
      expect(panel.querySelector('a')?.getAttribute('href')).toBe('#business-layer/collections/1')
      expect(navigate).not.toHaveBeenCalled()
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
      await flushPromises()
      expect(document.querySelector('.usage-popover')).toBeNull()
      expect(document.activeElement).toBe(button.element)
    },
  )

  it('uses singular attribute wording and supports keyboard activation and outside dismissal', async () => {
    const wrapper = render({
      ...term,
      kind: 'business_attribute',
      virtual_reference_usage: { collection_count: 1, collections: [{ id: 2, name: 'Insurance' }] },
    })
    expect(wrapper.get('button').text()).toBe('1 collection')
    await wrapper.get('button').trigger('click')
    await flushPromises()
    const panel = document.querySelector<HTMLElement>('.usage-popover')!
    expect(panel.textContent).toContain(
      'This business attribute is imported into 1 other collection.',
    )
    expect(document.activeElement).toBe(panel)
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    await flushPromises()
    expect(document.querySelector('.usage-popover')).toBeNull()
  })

  it('keeps every target in a keyboard-focusable long list', async () => {
    const collections = Array.from({ length: 20 }, (_, id) => ({
      id: id + 1,
      name: `Collection ${id}`,
    }))
    const wrapper = render({
      ...term,
      virtual_reference_usage: { collection_count: 20, collections },
    })
    await wrapper.get('button').trigger('focus')
    await wrapper.get('button').trigger('keydown', { key: 'Tab' })
    const list = document.querySelector<HTMLElement>('.usage-collections')!
    expect(list.querySelectorAll('a')).toHaveLength(20)
    expect(document.activeElement).toBe(list)
    list.dispatchEvent(new FocusEvent('focusout', { bubbles: true, relatedTarget: document.body }))
    await flushPromises()
    expect(document.querySelector('.usage-popover')).toBeNull()
  })

  it.each([{ collections: [] }, { collections: [{ id: 7, name: '' }] }])(
    'reports unavailable metadata while retaining the validated count',
    async ({ collections }) => {
      const wrapper = render({
        ...term,
        virtual_reference_usage: { collection_count: 1, collections },
      })
      await wrapper.get('button').trigger('focus')
      expect(wrapper.get('button').text()).toBe('1 collection')
      expect(document.querySelector('.usage-popover')?.textContent).toContain(
        'Unavailable collection',
      )
      expect(document.querySelector('.usage-popover [role="alert"]')?.textContent).toContain(
        'unavailable',
      )
      expect(document.querySelector('.usage-popover a')).toBeNull()
    },
  )
})
