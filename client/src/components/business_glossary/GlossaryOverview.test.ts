import { flushPromises, mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import GlossaryOverview from './GlossaryOverview.vue'
import CreateGlossaryPage from './CreateGlossaryPage.vue'
import { chooseSelectOption } from '../../testUtils'

const currentUser = {
  id: 1,
  username: 'alice',
  firstname: 'Alice',
  lastname: 'Example',
  email: 'alice@example.com',
  is_disabled: false,
  roles_and_responsibilities: [],
  role: 'guest' as const,
}
const domains = [
  { id: 10, name: 'Finance', description: 'Finance data', functional_owner_id: 1 },
  { id: 11, name: 'Risk', description: 'Risk data', functional_owner_id: 2 },
]
const users = [
  currentUser,
  {
    id: 2,
    username: 'bob',
    firstname: 'Bob',
    lastname: 'Example',
    email: 'bob@example.com',
    is_disabled: false,
    roles_and_responsibilities: [],
    role: 'guest' as const,
  },
]

function createGlossaries(count: number) {
  return Array.from({ length: count }, (_, index) => ({
    id: index + 1,
    name: `${index < count / 2 ? 'A' : 'B'} glossary ${index + 1}`,
    description: `Definition ${index + 1}`,
    domain_id: index % 2 ? 11 : 10,
    glossary_owner_id: index % 2 ? 2 : 1,
  }))
}

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

function stubGlossaryData(
  count: number,
  termCounts = Array.from({ length: count }, (_, index) => index),
) {
  const fetchMock = vi
    .fn()
    .mockResolvedValueOnce(jsonResponse(createGlossaries(count)))
    .mockResolvedValueOnce(jsonResponse(domains))
    .mockResolvedValueOnce(jsonResponse(users))
  termCounts.forEach((total) =>
    fetchMock.mockResolvedValueOnce(jsonResponse({ items: [], total, offset: 0, limit: 1 })),
  )
  vi.stubGlobal('fetch', fetchMock)
}

afterEach(() => vi.unstubAllGlobals())

describe('GlossaryOverview', () => {
  it.each([false, true])(
    'preserves the creation identity for collection context %s',
    async (collectionContext) => {
      // Collections stay green in the shared editor; ordinary Glossaries retain their purple identity.
      vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse([])))
      const wrapper = mount(CreateGlossaryPage, {
        props: { currentUser, collectionContext },
        attachTo: document.body,
      })
      await flushPromises()
      expect(wrapper.get('.entity-hero--bleed').attributes('data-hero-family')).toBe(
        collectionContext ? 'business-layer' : 'glossary',
      )
      expect(wrapper.get('.entity-hero-icon').attributes('data-entity-type')).toBe(
        collectionContext ? 'business_layer' : 'glossary',
      )
      // Creation copy and accessible guidance consistently use the selected container's language.
      const container = collectionContext ? 'Collection' : 'glossary'
      expect(wrapper.text()).toContain(`Parent ${container} (optional)`)
      expect(wrapper.text()).toContain(
        `Relationships with other ${collectionContext ? 'Collections' : 'glossaries'}`,
      )
      expect(wrapper.text()).not.toMatch(
        collectionContext ? /\bglossar(?:y|ies)\b/i : /\bcollections?\b/i,
      )
      expect(wrapper.get('.glossary-guidance').attributes('aria-label')).toBe(
        collectionContext ? 'Collection guidance' : 'Glossary guidance',
      )
      expect(wrapper.get('.glossary-related-links a').attributes('href')).toBe(
        collectionContext ? '#business-layer' : '#glossary',
      )
      await wrapper.get('#glossary-status').trigger('click')
      expect(document.querySelector('#glossary-status-listbox')?.textContent).toContain(
        `Restricted ${container} access.`,
      )
      wrapper.unmount()
    },
  )
  it('uses Collection wording while loading and after a choice-loading failure', async () => {
    // Transient states must use the same terminology as the rendered Collection form.
    let rejectChoices: ((reason: unknown) => void) | undefined
    const choices = new Promise<Response>((_resolve, reject) => {
      rejectChoices = reject
    })
    vi.stubGlobal(
      'fetch',
      vi.fn(() => choices),
    )
    const wrapper = mount(CreateGlossaryPage, { props: { currentUser, collectionContext: true } })
    expect(wrapper.get('[role="status"]').text()).toBe('Loading domains, users and Collections...')
    rejectChoices?.(null)
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Collections')
    expect(wrapper.text()).not.toMatch(/\bglossar(?:y|ies)\b/i)
    wrapper.unmount()
  })
  it('announces embedded creation and preserves catalogue filters when the editor cancels', async () => {
    // The parent follows the editor's frame ownership while the catalogue keeps its existing state.
    stubGlossaryData(4)
    const wrapper = mount(GlossaryOverview, {
      props: { currentUser, collectionContext: true, embedded: true },
      global: {
        stubs: {
          CreateGlossaryPage: {
            name: 'CreateGlossaryPage',
            emits: ['cancel'],
            template: '<section>Collection editor</section>',
          },
        },
      },
    })
    await flushPromises()
    await wrapper.get('#glossary-search').setValue('A glossary')
    expect(wrapper.find('header.results-heading').exists()).toBe(false)
    expect(wrapper.find('#glossary-title').exists()).toBe(false)
    expect(wrapper.get('.glossaries').attributes('aria-label')).toBe('Collections')
    wrapper.vm.startCreating()
    await flushPromises()
    expect(wrapper.emitted('creationChange')).toEqual([[true]])
    expect(wrapper.find('.glossary-create').exists()).toBe(true)
    wrapper.findComponent({ name: 'CreateGlossaryPage' }).vm.$emit('cancel')
    await flushPromises()
    expect(wrapper.emitted('creationChange')).toEqual([[true], [false]])
    expect((wrapper.get('#glossary-search').element as HTMLInputElement).value).toBe('A glossary')
    wrapper.unmount()
  })
  it('searches real glossary, domain and owner fields and clears actual filters', async () => {
    stubGlossaryData(4)
    const wrapper = mount(GlossaryOverview, {
      props: { currentUser },
      attachTo: document.body,
      global: { stubs: { teleport: true } },
    })
    await flushPromises()

    expect(wrapper.get('h1').text()).toBe('Business glossaries at your organization')
    expect(wrapper.get('.marketplace-page-frame > .glossaries-hero h1').text()).toBe(
      'Business glossaries at your organization',
    )
    expect(wrapper.get('.marketplace-brand-statement').text()).toBe(
      'One language. Shared understanding.',
    )
    expect(wrapper.get('nav[aria-label="Breadcrumb"] a').attributes('href')).toBe('#discover')
    expect(wrapper.get('nav[aria-label="Breadcrumb"] [aria-current="page"]').text()).toBe(
      'Glossaries',
    )
    expect(wrapper.get('caption').text()).toContain('business term counts')
    expect(wrapper.findAll('tbody tr')).toHaveLength(4)
    expect(wrapper.findAll('tbody .glossary-term-count').map((cell) => cell.text())).toEqual([
      '0',
      '1',
      '2',
      '3',
    ])
    expect(wrapper.get('thead').text()).toContain('Business terms')
    expect(fetch).toHaveBeenCalledWith(
      '/api/glossaries/1/terms?offset=0&limit=1&kinds=business_term',
      expect.objectContaining({ method: 'GET' }),
    )

    await wrapper.get('#glossary-search').setValue('bob')
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    expect(wrapper.get('tbody').text()).toContain('Risk')
    expect(wrapper.get('tbody').text()).toContain('Bob Example')

    await wrapper.get('#glossary-search').setValue('')
    await wrapper.get('#glossary-domains-trigger').trigger('click')
    await wrapper.get('input[type="checkbox"][value="10"]').setValue(true)
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    await chooseSelectOption(wrapper, 'filter-by-glossary-owner', 'bob')
    expect(wrapper.findAll('tbody tr')).toHaveLength(0)
    expect(wrapper.get('.empty-state h2').text()).toBe('No glossaries match your filters')
    await wrapper.get('.empty-state .secondary-button').trigger('click')
    expect(wrapper.findAll('tbody tr')).toHaveLength(4)
    wrapper.unmount()
  })

  it('finds collection owners by name and preserves selection when a search is cancelled', async () => {
    // Readers can locate an Owner without scrolling the full list or changing their collection search.
    stubGlossaryData(4)
    const wrapper = mount(GlossaryOverview, {
      props: { currentUser, collectionContext: true, embedded: true },
      attachTo: document.body,
      global: { stubs: { teleport: true } },
    })
    await flushPromises()
    const trigger = wrapper.get('#filter-by-glossary-owner')
    await trigger.trigger('keydown', { key: 'ArrowDown' })
    const search = wrapper.get('#filter-by-glossary-owner-search')
    expect(document.activeElement).toBe(search.element)
    await search.setValue('BOB')
    expect(wrapper.findAll('[role="option"]')).toHaveLength(1)
    expect(wrapper.get('[role="option"]').text()).toContain('Bob Example')
    await wrapper.get('[role="option"]').trigger('click')
    expect(trigger.text()).toContain('Bob Example')
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    expect(wrapper.get('tbody').text()).not.toContain('Alice Example')
    // Empty matches and Escape do not replace the selected Owner or the result set.
    await trigger.trigger('click')
    expect(wrapper.get<HTMLInputElement>('#filter-by-glossary-owner-search').element.value).toBe('')
    await wrapper.get('#filter-by-glossary-owner-search').setValue('no matching owner')
    expect(wrapper.findAll('[role="option"]')).toHaveLength(0)
    expect(wrapper.get('.app-select__empty').text()).toBe('No options found')
    await wrapper.get('#filter-by-glossary-owner-search').trigger('keydown', { key: 'Escape' })
    expect(trigger.attributes('aria-expanded')).toBe('false')
    expect(document.activeElement).toBe(trigger.element)
    expect(trigger.text()).toContain('Bob Example')
    await chooseSelectOption(wrapper, 'filter-by-glossary-owner', 'All owners')
    expect(wrapper.findAll('tbody tr')).toHaveLength(4)
    wrapper.unmount()
  })

  it('searches and immediately combines domain choices in the shared dropdown', async () => {
    // Collection and Glossary catalogues retain multi-domain selection without an Apply step.
    stubGlossaryData(4)
    const wrapper = mount(GlossaryOverview, {
      props: { currentUser, collectionContext: true, embedded: true },
      attachTo: document.body,
      global: { stubs: { teleport: true } },
    })
    await flushPromises()
    const trigger = wrapper.get('#glossary-domains-trigger')
    expect(trigger.text()).toBe('All domains')
    expect(wrapper.find('#glossary-domains-panel').exists()).toBe(false)
    await trigger.trigger('keydown', { key: 'ArrowDown' })
    expect(trigger.attributes('aria-expanded')).toBe('true')
    await wrapper.get('#glossary-domains-search').setValue('fin')
    expect(wrapper.findAll('.filter-tree__row')).toHaveLength(1)
    await wrapper.get('input[value="10"]').setValue(true)
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    expect(trigger.text()).toBe('Selected domains · 1')
    await wrapper.get('#glossary-domains-search').setValue('')
    await wrapper.get('input[value="11"]').setValue(true)
    expect(wrapper.findAll('tbody tr')).toHaveLength(4)
    expect(trigger.text()).toBe('Selected domains · 2')
    await wrapper.get('#glossary-domains-search').setValue('no matching domain')
    expect(wrapper.get('.filter-tree__empty').text()).toBe('No domains found')
    await wrapper.get('.filter-dropdown__footer button').trigger('click')
    expect(trigger.text()).toBe('All domains')
    expect(wrapper.findAll('tbody tr')).toHaveLength(4)
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await nextTick()
    expect(trigger.attributes('aria-expanded')).toBe('false')
    expect(document.activeElement).toBe(trigger.element)
    wrapper.unmount()
  })

  it('sorts glossary names and resets pagination when a first letter is selected', async () => {
    stubGlossaryData(12)
    const wrapper = mount(GlossaryOverview, { props: { currentUser } })
    await flushPromises()

    expect(wrapper.findAll('tbody tr')).toHaveLength(10)
    expect(wrapper.get('.glossary-results__footer').text()).toContain('Showing 1–10 of 12')
    await wrapper.get('[aria-label="Page 2"]').trigger('click')
    expect(wrapper.get('tbody').text()).toContain('B glossary 8')

    await wrapper.get('[aria-label="Filter glossaries by A"]').trigger('click')
    expect(wrapper.findAll('tbody tr')).toHaveLength(6)
    expect(wrapper.get('.glossary-results__footer').text()).toContain('Showing 1–6 of 6')
    expect(wrapper.get('th').attributes('aria-sort')).toBe('ascending')
    await wrapper.get('[aria-label="Sort glossary names descending"]').trigger('click')
    expect(wrapper.get('th').attributes('aria-sort')).toBe('descending')
  })

  it('links each glossary name to its detail route', async () => {
    stubGlossaryData(1)
    const wrapper = mount(GlossaryOverview, { props: { currentUser } })
    await flushPromises()

    expect(wrapper.get('tbody a').attributes('href')).toBe('#glossary/1')
    await wrapper.get('tbody a').trigger('click')
    expect(wrapper.emitted('view')).toEqual([[1]])
  })

  it('discloses mobile filters while retaining search and returns focus on Escape', async () => {
    vi.stubGlobal(
      'matchMedia',
      vi.fn(() => ({ matches: true, addEventListener: vi.fn(), removeEventListener: vi.fn() })),
    )
    stubGlossaryData(2)
    const wrapper = mount(GlossaryOverview, { props: { currentUser }, attachTo: document.body })
    await flushPromises()
    const trigger = wrapper.get('.marketplace-filter-panel__trigger')
    await trigger.trigger('click')
    await nextTick()
    const panel = wrapper.get('.marketplace-filter-panel')
    expect(wrapper.get('.marketplace-filter-panel__body').isVisible()).toBe(true)
    expect(wrapper.get('#glossary-search').isVisible()).toBe(true)
    expect(wrapper.find('[role="dialog"]').exists()).toBe(false)
    expect(wrapper.get('.marketplace-filter-panel__heading h2').text()).toBe('Filters')
    expect(wrapper.get('.marketplace-filter-panel__clear').text()).toBe('Clear all')

    await panel.trigger('keydown', { key: 'Escape' })
    await nextTick()
    await flushPromises()
    expect(trigger.attributes('aria-expanded')).toBe('false')
    expect(trigger.element).toBe(document.activeElement)
    wrapper.unmount()
  })
})
