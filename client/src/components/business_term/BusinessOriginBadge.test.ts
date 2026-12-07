import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { BusinessTerm } from '../../services/businessTerms'
import BusinessOriginBadge from './BusinessOriginBadge.vue'

enableAutoUnmount(afterEach)
const term: BusinessTerm = {
  id: 400,
  glossary_id: 20,
  parent_id: null,
  parent: null,
  name: 'Customer identifier',
  definition: 'Shared identifier',
  kind: 'business_attribute',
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
  referenced_business_concept_id: 30,
  is_imported: true,
  origin: {
    collection: { id: 11, name: 'Shared meaning' },
    data_domain: { id: 10, name: 'Customer data' },
    owner: { id: 1, display_name: 'Anna Example' },
    archived: false,
  },
}
const render = (value = term) =>
  mount(BusinessOriginBadge, { props: { term: value }, attachTo: document.body })

describe('Business Origin badge', () => {
  it('uses the quiet shared badge for a local concept', () => {
    const wrapper = render({
      ...term,
      is_imported: false,
      referenced_business_concept_id: null,
      origin: null,
    })
    expect(wrapper.get('.marketplace-status-badge--neutral').text()).toBe('Local')
    expect(wrapper.find('button').exists()).toBe(false)
  })

  it('uses the shared informational badge sizing and keeps the reference icon', () => {
    const wrapper = render()
    expect(wrapper.get('button .marketplace-status-badge--info').text()).toBe('Imported')
    expect(wrapper.get('button .lucide-external-link').attributes('aria-hidden')).toBe('true')
    expect(wrapper.get('button').attributes('aria-label')).toContain(term.name)
  })

  it.each(['pointerenter', 'focus', 'click'])(
    'reveals source context on %s without row navigation',
    async (event) => {
      const wrapper = render()
      const navigate = vi.fn()
      wrapper.element.parentElement!.addEventListener('click', navigate, { once: true })
      await wrapper.get('button').trigger(event)
      await flushPromises()
      const panel = document.querySelector<HTMLElement>('.origin-popover')!
      expect(panel.textContent).toContain('Customer identifier')
      expect(panel.textContent).toContain('Business attribute')
      expect(panel.textContent).toContain('Shared meaning')
      expect(panel.textContent).toContain('Customer data')
      expect(panel.textContent).toContain('Anna Example')
      expect(panel.textContent).toContain(
        'definition and governance are managed in the original Collection',
      )
      expect(panel.querySelector('a[href="#business-terms/30"]')).not.toBeNull()
      expect(navigate).not.toHaveBeenCalled()
      document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
      await flushPromises()
      expect(document.querySelector('.origin-popover')).toBeNull()
      expect(document.activeElement).toBe(wrapper.get('button').element)
    },
  )

  it('exposes missing source metadata rather than rendering broken fields', async () => {
    const wrapper = render({ ...term, origin: null })
    await wrapper.get('button').trigger('focus')
    expect(document.querySelector('.origin-popover')?.textContent).toContain('Unavailable')
    expect(document.querySelector('[role="alert"]')?.textContent).toContain(
      'Origin details are unavailable',
    )
  })
})
