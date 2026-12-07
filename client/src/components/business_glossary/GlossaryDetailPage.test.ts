import { setAnonymousVisitor } from '../../services/accessState'
import { directoryResponse } from '../../testUtils'
import { flushAsyncViews as flushPromises } from '../../testUtils'
import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import GlossaryDetailPage from './GlossaryDetailPage.vue'
import ReportIssueDialog from '../data_issues/ReportIssueDialog.vue'
import { getEffectiveCapabilities } from '../../services/authorization'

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
const glossary = {
  id: 20,
  name: 'Customer glossary',
  description: 'Customer vocabulary',
  domain_id: 10,
  glossary_owner_id: 1,
  status: 'public' as const,
}
const domain = { id: 10, name: 'Finance', description: 'Finance data', functional_owner_id: 1 }
const term = {
  id: 30,
  glossary_id: 20,
  name: 'Customer',
  definition: 'A person or organisation that holds a company product.',
  business_term_owner_id: 1,
  status: 'published' as const,
  archived: false,
  published_revision_id: 300,
}

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

function stubGlossaryDetailApi(businessTerms: unknown[] = [term]) {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input).replace('/api/public/', '/api/')
      if (path === '/api/glossaries/20') return jsonResponse(glossary)
      if (path.startsWith('/api/domains?')) return jsonResponse([domain])
      const directory = directoryResponse(path, [currentUser])
      if (directory) return directory
      if (path.startsWith('/api/business-terms?glossary_id=20')) {
        if (path.includes('paged=true'))
          return jsonResponse({
            items: businessTerms,
            total: businessTerms.length,
            origin_counts: { local: businessTerms.length, imported: 0 },
            kind_counts: {},
            status_counts: {},
            owners: [{ id: 1, display_name: 'Alice Example' }],
            letters: ['C'],
          })
        return jsonResponse(businessTerms)
      }
      if (path.startsWith('/api/glossaries/20/graph'))
        return jsonResponse({
          mode: 'glossary_model',
          glossary_id: 20,
          root_id: null,
          nodes: [],
          edges: [],
          total_nodes: 0,
          total_edges: 0,
          page_size: 200,
          truncation: { truncated: false, reasons: [], next_cursor: null },
        })
      throw new Error(`Unexpected request: ${path}`)
    }),
  )
}

describe('GlossaryDetailPage', () => {
  it.each(['business_object', 'business_attribute'])(
    'imports a Collection containing %s from the hero menu and confirms the destination',
    async (kind) => {
      stubGlossaryDetailApi([{ ...term, kind }])
      const wrapper = mount(GlossaryDetailPage, {
        props: { glossaryId: 20, collectionContext: true, currentUser },
        global: {
          stubs: {
            VirtualReferenceDialog: {
              name: 'VirtualReferenceDialog',
              props: ['glossary', 'term'],
              template: '<div />',
            },
          },
        },
      })
      try {
        await flushPromises()
        await wrapper.get('.actions-trigger').trigger('click')
        const action = wrapper
          .findAll('[role="menuitem"]')
          .find((item) => item.text() === 'Import as virtual references')!
        expect(action.exists()).toBe(true)
        await action.trigger('click')
        await flushPromises()
        const dialog = wrapper.findComponent({ name: 'VirtualReferenceDialog' })
        expect(dialog.props('glossary').id).toBe(20)
        expect(dialog.props('term')).toBeUndefined()
        dialog.vm.$emit(
          'collectionImported',
          { created_count: 54, skipped_count: 2 },
          { id: 21, name: 'Insurance' },
        )
        await flushPromises()
        expect(wrapper.text()).toContain(
          'Imported 54 virtual references into Insurance. 2 existing concepts were preserved.',
        )
        expect(wrapper.get('a[href="#business-layer/collections/21"]').text()).toBe(
          'View Collection',
        )
        expect(wrapper.findComponent({ name: 'VirtualReferenceDialog' }).exists()).toBe(false)
      } finally {
        wrapper.unmount()
      }
    },
  )

  it.each([false, true])(
    'hides the hero import action for an empty Collection with restored filters: %s',
    async (restored) => {
      stubGlossaryDetailApi([])
      const previousHash = window.location.hash
      if (restored) window.history.replaceState({}, '', '#glossary/20?q=nomatch')
      const wrapper = mount(GlossaryDetailPage, {
        props: { glossaryId: 20, collectionContext: true, currentUser },
      })
      try {
        await flushPromises()
        const actions = wrapper.find('.marketplace-page-header__action-group .actions-trigger')
        if (actions.exists()) await actions.trigger('click')
        expect(
          wrapper
            .findAll('[role="menuitem"]')
            .some((item) => item.text() === 'Import as virtual references'),
        ).toBe(false)
        expect(wrapper.get('#glossary-terms-title').text()).toBe('This collection is empty')
        expect(wrapper.find('.glossary-terms-heading').exists()).toBe(false)
      } finally {
        wrapper.unmount()
        window.history.replaceState({}, '', previousHash || '#')
      }
    },
  )

  it.each([false, true])(
    'keeps Collection-wide import available when search matches no members with restored filters: %s',
    async (restored) => {
      stubGlossaryDetailApi([{ ...term, kind: 'business_object' }])
      const previousHash = window.location.hash
      if (restored) window.history.replaceState({}, '', '#glossary/20?q=nomatch')
      const originalFetch = globalThis.fetch
      vi.stubGlobal(
        'fetch',
        vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
          if (String(input).includes('q=nomatch'))
            return jsonResponse({
              items: [],
              total: 0,
              origin_counts: {},
              used_in_counts: {},
              kind_counts: {},
              status_counts: {},
              owners: [],
              letters: [],
            })
          return originalFetch(input, init)
        }),
      )
      const wrapper = mount(GlossaryDetailPage, {
        props: { glossaryId: 20, collectionContext: true, currentUser },
      })
      try {
        await flushPromises()
        if (!restored)
          await wrapper
            .get('input[placeholder="Search terms or definitions..."]')
            .setValue('nomatch')
        await new Promise((resolve) => setTimeout(resolve, 300))
        await flushPromises()
        expect(wrapper.find('.guided-empty-state').exists()).toBe(false)
        expect(wrapper.get('.glossary-terms-empty h3').text()).toBe(
          'No matching business terms found',
        )
        await wrapper
          .get('.marketplace-page-header__action-group .actions-trigger')
          .trigger('click')
        expect(
          wrapper
            .findAll('[role="menuitem"]')
            .some((item) => item.text() === 'Import as virtual references'),
        ).toBe(true)
      } finally {
        wrapper.unmount()
        window.history.replaceState({}, '', previousHash || '#')
      }
    },
  )

  it.each([
    [false, currentUser],
    [true, undefined],
    [true, { ...currentUser, is_disabled: true }],
  ])(
    'does not expose bulk import outside an enabled signed-in Collection context',
    async (collectionContext, user) => {
      stubGlossaryDetailApi()
      const wrapper = mount(GlossaryDetailPage, {
        props: { glossaryId: 20, collectionContext, currentUser: user },
      })
      try {
        await flushPromises()
        const actions = wrapper.find('.actions-trigger')
        if (actions.exists()) await actions.trigger('click')
        expect(
          wrapper
            .findAll('[role="menuitem"]')
            .some((item) => item.text() === 'Import as virtual references'),
        ).toBe(false)
      } finally {
        wrapper.unmount()
      }
    },
  )

  it('renders Used in between Origin and Owner and combines and resets usage filters', async () => {
    stubGlossaryDetailApi([
      {
        ...term,
        kind: 'business_object',
        virtual_reference_usage: {
          collection_count: 1,
          collections: [{ id: 99, name: 'Insurance' }],
        },
      },
    ])
    const fetchMock = vi.mocked(fetch)
    const previous = fetchMock.getMockImplementation()!
    fetchMock.mockImplementation(async (input, init) => {
      const response = await previous(input, init)
      if (String(input).includes('paged=true')) {
        return jsonResponse({ ...(await response.json()), used_in_counts: { used: 12, unused: 5 } })
      }
      return response
    })
    const wrapper = mount(GlossaryDetailPage, {
      props: { glossaryId: 20, collectionContext: true, currentUser },
    })
    try {
      await flushPromises()
      expect(wrapper.findAll('th').map((header) => header.text())).toEqual([
        'Name',
        'Type',
        'Definition',
        'Status',
        'Origin',
        'Used in',
        'Owner',
        'Open term',
      ])
      expect(wrapper.text()).toContain('1 collection')
      expect(wrapper.text()).toContain('Imported into others (12)')
      expect(wrapper.text()).toContain('Not imported (5)')
      await wrapper.get('input[value="true"]').setValue(true)
      await wrapper.get('input[value="local"]').setValue(true)
      await wrapper.get('input[value="published"]').setValue(true)
      await wrapper.get('#glossary-term-search').setValue('Customer')
      await vi.waitFor(() => {
        const calls = fetchMock.mock.calls
          .map(([url]) => String(url))
          .filter((url) => url.includes('paged=true'))
        const query = new URL(calls[calls.length - 1], 'http://localhost').searchParams
        expect(query.get('used_in_other_collections')).toBe('true')
        expect(query.get('origin')).toBe('local')
        expect(query.get('statuses')).toBe('published')
        expect(query.get('q')).toBe('Customer')
      })
      await wrapper.get('input[value="true"]').setValue(false)
      await wrapper.get('input[value="false"]').setValue(true)
      await vi.waitFor(() => {
        const calls = fetchMock.mock.calls
          .map(([url]) => String(url))
          .filter((url) => url.includes('paged=true'))
        expect(calls[calls.length - 1]).toContain('used_in_other_collections=false')
      })
      await wrapper.get('.marketplace-filter-panel__heading button').trigger('click')
      await vi.waitFor(() => {
        const calls = fetchMock.mock.calls
          .map(([url]) => String(url))
          .filter((url) => url.includes('paged=true'))
        expect(calls[calls.length - 1]).not.toContain('used_in_other_collections')
      })
      expect(wrapper.get<HTMLInputElement>('input[value="false"]').element.checked).toBe(false)
    } finally {
      wrapper.unmount()
    }
  })

  it('returns to an available Collection page when the catalogue shrinks during pagination', async () => {
    stubGlossaryDetailApi()
    const fetchMock = vi.mocked(fetch)
    const previous = fetchMock.getMockImplementation()!
    const offsets: number[] = []
    fetchMock.mockImplementation(async (input, init) => {
      const path = String(input)
      if (path.includes('/api/business-terms?') && path.includes('paged=true')) {
        const offset = Number(new URL(path, 'http://localhost').searchParams.get('offset'))
        offsets.push(offset)
        return jsonResponse({
          items: offset === 0 ? [{ ...term, kind: 'business_object' }] : [],
          total: offsets.length === 1 ? 11 : 1,
          origin_counts: { local: 1, imported: 0 },
          kind_counts: { business_object: 1 },
          status_counts: { published: 1 },
          owners: [],
          letters: ['C'],
        })
      }
      return previous(input, init)
    })
    const wrapper = mount(GlossaryDetailPage, {
      props: { glossaryId: 20, collectionContext: true, currentUser },
    })
    try {
      await flushPromises()
      await wrapper.get('button[aria-label="Next page"]').trigger('click')
      await vi.waitFor(() => expect(offsets).toEqual([0, 10, 0]))
      expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    } finally {
      wrapper.unmount()
    }
  })

  it('sends combined Collection filters, preserves local row identity and resets Origin', async () => {
    const local = { ...term, id: 31, name: 'Local label', kind: 'business_attribute' }
    const imported = {
      ...term,
      id: 400,
      kind: 'business_object',
      is_imported: true,
      referenced_business_concept_id: 30,
    }
    stubGlossaryDetailApi([local, imported])
    const fetchMock = vi.mocked(fetch)
    const previous = fetchMock.getMockImplementation()!
    fetchMock.mockImplementation(async (input, init) => {
      const path = String(input)
      if (path.includes('/api/business-terms?') && path.includes('paged=true')) {
        const query = new URL(path, 'http://localhost').searchParams
        const origins = query.getAll('origin')
        const items =
          origins.length === 1
            ? origins[0] === 'imported'
              ? [imported]
              : [local]
            : [local, imported]
        return jsonResponse({
          items,
          total: items.length,
          origin_counts: { local: 100, imported: 20 },
          kind_counts: { business_object: 20, business_attribute: 100 },
          status_counts: { published: 120 },
          owners: [{ id: 1, display_name: 'Alice Example' }],
          letters: ['C', 'L'],
        })
      }
      return previous(input, init)
    })
    const wrapper = mount(GlossaryDetailPage, {
      props: { glossaryId: 20, collectionContext: true, currentUser },
    })
    try {
      await flushPromises()
      expect(wrapper.text()).toContain('Local (100)')
      expect(wrapper.text()).toContain('Imported (20)')
      await wrapper.get('input[value="imported"]').setValue(true)
      await vi.waitFor(() => expect(wrapper.findAll('tbody tr')).toHaveLength(1))
      expect(wrapper.get('tbody a').attributes('href')).toBe('#business-terms/400')
      await wrapper.get('tbody a').trigger('click')
      expect(wrapper.emitted('openBusinessTerm')).toEqual([[400]])
      await wrapper.get('input[value="business_object"]').setValue(true)
      await wrapper.get('input[value="published"]').setValue(true)
      await wrapper.get('#glossary-term-search').setValue('Customer')
      await vi.waitFor(() => {
        const calls = fetchMock.mock.calls
          .map(([url]) => String(url))
          .filter((url) => url.includes('paged=true'))
        const query = new URL(calls[calls.length - 1], 'http://localhost').searchParams
        expect(query.get('origin')).toBe('imported')
        expect(query.get('kinds')).toBe('business_object')
        expect(query.get('statuses')).toBe('published')
        expect(query.get('q')).toBe('Customer')
      })
      await wrapper.get('.marketplace-filter-panel__heading button').trigger('click')
      await vi.waitFor(() => expect(wrapper.findAll('tbody tr')).toHaveLength(2))
      expect(wrapper.get<HTMLInputElement>('input[value="imported"]').element.checked).toBe(false)
      await wrapper.get('input[value="local"]').setValue(true)
      await vi.waitFor(() => expect(wrapper.findAll('tbody tr')).toHaveLength(1))
      expect(wrapper.get('tbody a').attributes('href')).toBe('#business-terms/31')
    } finally {
      wrapper.unmount()
    }
  })

  it('uses the compact Business layer hero for Collections while retaining the full description in About', async () => {
    // Collection readers keep their catalogue context without losing the complete business definition.
    stubGlossaryDetailApi()
    const wrapper = mount(GlossaryDetailPage, {
      props: { glossaryId: 20, collectionContext: true, currentUser },
    })
    await flushPromises()
    const hero = wrapper.get('.glossary-detail-hero')
    expect(hero.attributes('data-hero-family')).toBe('business-layer')
    expect(hero.attributes('data-entity-emphasis')).toBe('overview')
    expect(
      hero.get('.page-header--browse .app-breadcrumb').attributes('data-breadcrumb-placement'),
    ).toBe('integrated')
    expect(hero.get('.entity-hero-icon').attributes('data-entity-icon')).toBe('shapes')
    expect(wrapper.find('.marketplace-brand-statement').exists()).toBe(false)
    await wrapper.get('#glossary-about-tab').trigger('click')
    expect(wrapper.get('#glossary-about-panel').text()).toContain(glossary.description)
    await wrapper.setProps({ collectionContext: false })
    expect(hero.attributes('data-hero-family')).toBe('glossary')
    expect(hero.attributes('data-entity-emphasis')).toBe('detail')
    expect(hero.classes()).not.toContain('glossary-detail-hero--collection')
    wrapper.unmount()
  })
  it('supports Home, End and wrapping arrow navigation without moving the page layout', async () => {
    // Vocabulary readers can move between sections with the same keyboard rules as other details.
    stubGlossaryDetailApi()
    const wrapper = mount(GlossaryDetailPage, {
      props: { glossaryId: 20, currentUser },
      attachTo: document.body,
    })
    try {
      await flushPromises()
      await wrapper.get('#glossary-terms-tab').trigger('keydown', { key: 'End' })
      expect(wrapper.get('#glossary-about-tab').attributes('aria-selected')).toBe('true')
      expect(document.activeElement?.id).toBe('glossary-about-tab')
      expect(wrapper.get('#glossary-about-panel').attributes('aria-labelledby')).toBe(
        'glossary-about-tab',
      )
      await wrapper.get('#glossary-about-tab').trigger('keydown', { key: 'ArrowRight' })
      expect(wrapper.get('#glossary-terms-tab').attributes('aria-selected')).toBe('true')
      await wrapper.get('#glossary-terms-tab').trigger('keydown', { key: 'ArrowLeft' })
      expect(wrapper.get('#glossary-about-tab').attributes('aria-selected')).toBe('true')
      await wrapper.get('#glossary-about-tab').trigger('keydown', { key: 'Home' })
      expect(wrapper.findAll('[role="tab"][tabindex="0"]')).toHaveLength(1)
      expect(document.activeElement?.id).toBe('glossary-terms-tab')
    } finally {
      wrapper.unmount()
    }
  })

  it.each([
    { collectionContext: false, populated: false },
    { collectionContext: true, populated: false },
    { collectionContext: false, populated: true },
    { collectionContext: true, populated: true },
  ])(
    'keeps Ownership and Tags in the catalogue flow, separate from filters (Collection: $collectionContext, populated: $populated)',
    async ({ collectionContext, populated }) => {
      // Short catalogues must not wait for the taller filter rail before showing their context.
      stubGlossaryDetailApi(
        populated ? (collectionContext ? [{ ...term, kind: 'business_object' }] : [term]) : [],
      )
      const wrapper = mount(GlossaryDetailPage, {
        props: { glossaryId: 20, collectionContext, currentUser },
      })
      await flushPromises()

      const catalogue = wrapper.get('.glossary-terms-card').element
      const context = wrapper.get('.glossary-context-rail').element
      expect(catalogue.parentElement).toBe(context.parentElement)
      expect(catalogue.parentElement?.contains(wrapper.get('#glossary-term-filters').element)).toBe(
        false,
      )
      wrapper.unmount()
    },
  )

  it('renders actual glossary metadata and its linked business terms', async () => {
    stubGlossaryDetailApi()
    const wrapper = mount(GlossaryDetailPage, { props: { glossaryId: 20, currentUser } })
    await flushPromises()

    // Scoped refinement follows the global left-rail pattern, separate from entity ownership.
    expect(wrapper.get('.glossary-detail-terms-layout').classes()).toContain(
      'marketplace-detail-layout--left',
    )
    expect(wrapper.find('.glossary-context-rail #glossary-term-filters').exists()).toBe(false)
    expect(wrapper.get('.glossary-detail-terms-layout').element.firstElementChild?.id).toBe(
      'glossary-term-filters',
    )
    expect(wrapper.get('h1').text()).toBe('Customer glossary')
    expect(wrapper.get('[aria-label="Breadcrumb"]').text()).toContain('Customer glossary')
    expect(wrapper.text()).toContain('Customer vocabulary')
    expect(wrapper.text()).toContain('Finance')
    expect(wrapper.get('.glossary-metadata').text()).toContain('Alice Example')
    expect(wrapper.text()).toContain('Public')
    expect(wrapper.text()).toContain('A person or organisation that holds a company product.')
    expect(wrapper.find('.guided-empty-state').exists()).toBe(false)
    expect(wrapper.get('.actions-trigger').text()).toBe('Actions')
    await wrapper.get('.actions-trigger').trigger('click')
    expect(wrapper.get('[aria-label="Edit Customer glossary"]').text()).toBe('Edit glossary')
    expect(wrapper.get('[data-testid="report-glossary-issue"]').text()).toBe('Report an issue')
    expect(wrapper.get('.glossary-tabs').text()).toContain('Business terms')
    expect(wrapper.get('.glossary-tabs').text()).toContain('About')
    await wrapper.get('[data-action-scope="collection"] .actions-trigger').trigger('click')
    expect(wrapper.get('[role="menu"][aria-label="Business terms actions"]').text()).toContain(
      'Add business term',
    )
    await wrapper.get('.glossary-transfer-menu__trigger').trigger('click')
    expect(wrapper.get('[role="menu"][aria-label="Glossary import and export"]').text()).toContain(
      'Import taxonomy',
    )
    await wrapper.get('[role="menuitem"]:has(.lucide-plus)').trigger('click')
    expect(wrapper.emitted('createBusinessTerm')).toEqual([[20]])
  })

  it('keeps Glossary edit navigation and opens a domain-routed issue report from Actions', async () => {
    // The same menu preserves edit authority and sends reporters to the Glossary's Data Domain.
    stubGlossaryDetailApi()
    const wrapper = mount(GlossaryDetailPage, {
      props: { glossaryId: 20, currentUser },
      attachTo: document.body,
    })
    try {
      await flushPromises()
      await wrapper.get('.actions-trigger').trigger('click')
      await wrapper.get('[aria-label="Edit Customer glossary"]').trigger('click')
      expect(wrapper.emitted('edit')).toEqual([[20]])
      expect(wrapper.find('[role="menu"][aria-label="Glossary actions"]').exists()).toBe(false)

      await wrapper.get('.actions-trigger').trigger('click')
      await wrapper.get('[data-testid="report-glossary-issue"]').trigger('click')
      const dialog = wrapper.getComponent(ReportIssueDialog)
      expect(dialog.props('subject')).toEqual({
        subject_type: 'glossary',
        subject_id: 20,
        role: 'PRIMARY',
      })
      expect(dialog.props('domainId')).toBe(10)
      expect(dialog.props('domainName')).toBe('Finance')
      expect(dialog.text()).toContain('Glossary')
    } finally {
      wrapper.unmount()
    }
  })

  it('hides the reporting action from a disabled member', async () => {
    // Disabled members cannot start an issue report even when a Glossary is readable.
    vi.mocked(getEffectiveCapabilities).mockResolvedValue({
      resource_type: 'glossary',
      edit: false,
      manage_relationships: false,
    })
    stubGlossaryDetailApi()
    const wrapper = mount(GlossaryDetailPage, {
      props: { glossaryId: 20, currentUser: { ...currentUser, is_disabled: true } },
    })
    await flushPromises()
    expect(wrapper.find('[role="menu"][aria-label="Glossary actions"]').exists()).toBe(false)
    expect(wrapper.findAll('.actions-trigger')).toHaveLength(1)
  })

  it.each([
    [false, false],
    [false, true],
    [true, false],
    [true, true],
  ])(
    'opens the existing AI action with create authority (Collection: %s, empty: %s)',
    async (collectionContext, empty) => {
      vi.mocked(getEffectiveCapabilities).mockImplementation(async (resourceType) => ({
        resource_type: resourceType,
        create: resourceType === 'business_term',
        edit: false,
        manage_relationships: false,
      }))
      stubGlossaryDetailApi(empty ? [] : [term])
      const wrapper = mount(GlossaryDetailPage, {
        props: { glossaryId: 20, currentUser, collectionContext },
        attachTo: document.body,
      })
      try {
        await flushPromises()
        const addImportTrigger = wrapper.get('[data-action-scope="collection"] .actions-trigger')
        expect(addImportTrigger.text()).toBe('Add / import')
        await addImportTrigger.trigger('click')
        const singleItemAction = wrapper.get('[role="menuitem"]:has(.lucide-plus)')
        expect(singleItemAction.text()).toBe(
          collectionContext ? 'Add an object or attribute' : 'Add business term',
        )
        const aiAction = wrapper
          .findAll('[role="menuitem"]')
          .find((item) =>
            item
              .text()
              .includes(
                collectionContext ? 'Add objects & attributes (AI)' : 'Add multiple terms (AI)',
              ),
          )
        expect(aiAction).toBeDefined()
        await aiAction?.trigger('click')
        await flushPromises()
        expect(document.body.querySelector('dialog[open]')?.textContent).toContain(
          collectionContext
            ? 'Add multiple objects & attributes (AI)'
            : 'Add multiple business terms (AI)',
        )
      } finally {
        wrapper.unmount()
      }
    },
  )

  it('places the graph tab between Relationships and About and shows the explorer', async () => {
    stubGlossaryDetailApi()
    const wrapper = mount(GlossaryDetailPage, {
      props: { glossaryId: 20, currentUser },
      global: {
        stubs: {
          TermRelationshipExplorer: {
            props: ['glossaryId'],
            template: '<div class="explorer-stub">{{ glossaryId }}</div>',
          },
        },
      },
    })
    await flushPromises()

    expect(wrapper.findAll('.glossary-tabs [role="tab"]').map((tab) => tab.text())).toEqual([
      'Business terms',
      'Relationships',
      'Graph',
      'AI mapper',
      'About',
    ])
    await wrapper.get('#glossary-graph-tab').trigger('click')
    await flushPromises()

    expect(wrapper.emitted('tabChange')).toEqual([[20, 'graph']])
    expect(wrapper.get('#glossary-graph-tab').attributes('aria-selected')).toBe('true')
    expect(wrapper.get('#glossary-graph-panel .explorer-stub').text()).toBe('20')
  })

  it('loads the glossary operation independently of the terms table, without a starting term', async () => {
    stubGlossaryDetailApi([{ ...term, status: 'draft', published_revision_id: null }])
    const wrapper = mount(GlossaryDetailPage, {
      props: { glossaryId: 20, currentUser, initialTab: 'graph' },
    })
    await flushPromises()

    expect(wrapper.get('#glossary-graph-panel').text()).toContain(
      'no published business terms to show in a graph',
    )
    expect(wrapper.find('#glossary-graph-root').exists()).toBe(false)
    expect(
      vi
        .mocked(fetch)
        .mock.calls.some(([url]) => String(url).startsWith('/api/glossaries/20/graph')),
    ).toBe(true)
  })

  it.each([false, true])(
    'opens shared educational relationship guidance on an empty page (Collection: %s)',
    async (collectionContext) => {
      stubGlossaryDetailApi([])
      const wrapper = mount(GlossaryDetailPage, {
        props: { glossaryId: 20, currentUser, collectionContext },
        attachTo: document.body,
      })
      try {
        await flushPromises()
        const trigger = wrapper.get('[aria-label="Learn more about linking with relationships"]')
        await trigger.trigger('click')
        await flushPromises()
        const dialog = wrapper.get('dialog.relationship-guide-dialog[open]')
        expect(dialog.get('h2').text()).toBe('Link with relationships')
        expect(dialog.findAll('tbody tr')).toHaveLength(4)
        await dialog.get('.tag-dialog__footer button').trigger('click')
        await flushPromises()
        expect(wrapper.find('dialog.relationship-guide-dialog').exists()).toBe(false)
        expect(document.activeElement).toBe(trigger.element)
        expect(wrapper.emitted('createBusinessTerm')).toBeUndefined()
      } finally {
        wrapper.unmount()
      }
    },
  )

  it.each([false, true])(
    'opens shared consistency guidance only on a genuinely empty page (Collection: %s)',
    async (collectionContext) => {
      stubGlossaryDetailApi([])
      const wrapper = mount(GlossaryDetailPage, {
        props: { glossaryId: 20, currentUser, collectionContext },
        attachTo: document.body,
      })
      try {
        await flushPromises()
        const trigger = wrapper.get(
          '[aria-label="Learn more about keeping business concepts consistent"]',
        )
        await trigger.trigger('click')
        await flushPromises()
        const dialog = wrapper.get('dialog.consistency-guide-dialog[open]')
        expect(dialog.get('h2').text()).toBe('Keep it consistent')
        expect(dialog.findAll('.consistency-practice')).toHaveLength(4)
        expect(dialog.findAll('button').some((button) => /open guide/i.test(button.text()))).toBe(
          false,
        )
        expect(dialog.find('a').exists()).toBe(false)
        await dialog.get('.tag-dialog__footer button').trigger('click')
        await flushPromises()
        expect(document.activeElement).toBe(trigger.element)
        expect(wrapper.emitted('createBusinessTerm')).toBeUndefined()
      } finally {
        wrapper.unmount()
      }
      stubGlossaryDetailApi(collectionContext ? [{ ...term, kind: 'business_object' }] : [term])
      const populated = mount(GlossaryDetailPage, {
        props: { glossaryId: 20, currentUser, collectionContext },
      })
      try {
        await flushPromises()
        expect(populated.find('.guided-empty-state').exists()).toBe(false)
        expect(populated.find('dialog.consistency-guide-dialog').exists()).toBe(false)
        expect(
          populated
            .find('[aria-label="Learn more about keeping business concepts consistent"]')
            .exists(),
        ).toBe(false)
        expect(populated.findAll('tbody tr')).toHaveLength(1)
      } finally {
        populated.unmount()
      }
    },
  )

  it.each([
    { collectionContext: false, populated: false },
    { collectionContext: true, populated: false },
    { collectionContext: false, populated: true },
    { collectionContext: true, populated: true },
  ])(
    'keeps Business Term guidance exclusive to empty Glossaries (Collection: $collectionContext, populated: $populated)',
    async ({ collectionContext, populated }) => {
      stubGlossaryDetailApi(
        populated ? (collectionContext ? [{ ...term, kind: 'business_object' }] : [term]) : [],
      )
      const wrapper = mount(GlossaryDetailPage, {
        props: { glossaryId: 20, currentUser, collectionContext },
        attachTo: document.body,
      })
      try {
        await flushPromises()
        expect(wrapper.find('dialog.business-term-guide-dialog').exists()).toBe(false)
        const trigger = wrapper.find('[aria-label="Learn more about adding business terms"]')
        expect(trigger.exists()).toBe(!collectionContext && !populated)
        if (!collectionContext && !populated) {
          await trigger.trigger('click')
          await flushPromises()
          const dialog = wrapper.get('dialog.business-term-guide-dialog[open]')
          expect(dialog.get('h2').text()).toBe('Add business terms')
          expect(dialog.get('.business-term-example__term').text()).toBe('Active Customer')
          expect(dialog.find('input, a').exists()).toBe(false)
          await dialog.get('.tag-dialog__footer button').trigger('click')
          await flushPromises()
          expect(document.activeElement).toBe(trigger.element)
          expect(wrapper.emitted('createBusinessTerm')).toBeUndefined()
        }
        if (populated) expect(wrapper.findAll('tbody tr')).toHaveLength(1)
      } finally {
        wrapper.unmount()
      }
    },
  )

  it.each([
    { collectionContext: false, populated: false },
    { collectionContext: true, populated: false },
    { collectionContext: false, populated: true },
    { collectionContext: true, populated: true },
  ])(
    'keeps definition guidance exclusive to empty Glossaries (Collection: $collectionContext, populated: $populated)',
    async ({ collectionContext, populated }) => {
      stubGlossaryDetailApi(
        populated ? (collectionContext ? [{ ...term, kind: 'business_object' }] : [term]) : [],
      )
      const wrapper = mount(GlossaryDetailPage, {
        props: { glossaryId: 20, currentUser, collectionContext },
        attachTo: document.body,
      })
      try {
        await flushPromises()
        expect(wrapper.find('dialog.definition-guide-dialog').exists()).toBe(false)
        const trigger = wrapper.find(
          '[aria-label="Learn more about writing clear business definitions"]',
        )
        expect(trigger.exists()).toBe(!collectionContext && !populated)
        if (!collectionContext && !populated) {
          await trigger.trigger('click')
          await flushPromises()
          const dialog = wrapper.get('dialog.definition-guide-dialog[open]')
          expect(dialog.get('h2').text()).toBe('Write clear definitions')
          expect(dialog.findAll('.definition-example__case')).toHaveLength(2)
          expect(dialog.find('input, a').exists()).toBe(false)
          await dialog.get('.tag-dialog__footer button').trigger('click')
          await flushPromises()
          expect(document.activeElement).toBe(trigger.element)
          expect(wrapper.emitted('createBusinessTerm')).toBeUndefined()
        }
        if (populated) expect(wrapper.findAll('tbody tr')).toHaveLength(1)
      } finally {
        wrapper.unmount()
      }
    },
  )

  it.each([false, true])(
    'guides an empty catalogue through the existing creation action (Collection: %s)',
    async (collectionContext) => {
      stubGlossaryDetailApi([])
      const wrapper = mount(GlossaryDetailPage, {
        props: { glossaryId: 20, currentUser, collectionContext },
      })
      try {
        await flushPromises()
        expect(wrapper.get('#glossary-terms-title').text()).toBe(
          collectionContext ? 'This collection is empty' : 'This glossary is empty',
        )
        expect(wrapper.find('.glossary-terms-heading').exists()).toBe(false)
        expect(wrapper.find('.glossary-terms-links').exists()).toBe(false)
        expect(wrapper.find('table').exists()).toBe(false)
        expect(wrapper.findAll('.guided-empty-state .actions-trigger')).toHaveLength(1)
        await wrapper.get('.guided-empty-state .actions-trigger').trigger('click')
        await wrapper.get('[role="menuitem"]:has(.lucide-plus)').trigger('click')
        expect(wrapper.emitted('createBusinessTerm')).toEqual([[20]])
      } finally {
        wrapper.unmount()
      }
    },
  )

  it.each([false, true])(
    'does not offer creation or imports to an empty catalogue reader (Collection: %s)',
    async (collectionContext) => {
      vi.mocked(getEffectiveCapabilities).mockImplementation(async (resourceType) => ({
        resource_type: resourceType,
        create: false,
        edit: false,
        manage_relationships: false,
      }))
      stubGlossaryDetailApi([])
      const wrapper = mount(GlossaryDetailPage, {
        props: { glossaryId: 20, currentUser, collectionContext },
      })
      try {
        await flushPromises()
        await wrapper.get('.guided-empty-state .actions-trigger').trigger('click')
        expect(wrapper.find('[role="menuitem"]:has(.lucide-plus)').exists()).toBe(false)
        expect(wrapper.find('[role="menuitem"]:has(.lucide-sparkles)').exists()).toBe(false)
        await wrapper.get('.glossary-transfer-menu__trigger').trigger('click')
        expect(
          wrapper
            .findAll('[role="menu"][aria-label="Glossary import and export"] [role="menuitem"]')
            .map((item) => item.text()),
        ).toEqual(['Export glossary to Excel'])
        const help = wrapper.get('.guided-empty-state__help')
        expect(help.text()).toContain(
          `Select the tiles above for more information about the different aspects of building a ${collectionContext ? 'collection' : 'glossary'}.`,
        )
        expect(help.find('button, a').exists()).toBe(false)
      } finally {
        wrapper.unmount()
      }
    },
  )

  it.each([false, true])(
    'keeps loading and failed reads distinct from onboarding, including retries (Collection: %s)',
    async (collectionContext) => {
      stubGlossaryDetailApi([])
      const originalFetch = globalThis.fetch
      let resolveRead!: (response: Response) => void
      let pending = new Promise<Response>((resolve) => {
        resolveRead = resolve
      })
      vi.stubGlobal(
        'fetch',
        vi.fn((input: RequestInfo | URL, init?: RequestInit) =>
          String(input).startsWith('/api/business-terms?glossary_id=20')
            ? pending
            : originalFetch(input, init),
        ),
      )
      const wrapper = mount(GlossaryDetailPage, {
        props: { glossaryId: 20, currentUser, collectionContext },
      })
      try {
        await flushPromises()
        expect(wrapper.find('.guided-empty-state').exists()).toBe(false)
        resolveRead(new Response(JSON.stringify({ detail: 'Read failed' }), { status: 500 }))
        await flushPromises()
        expect(wrapper.get('.glossary-terms-empty--error [role="alert"]').text()).toBeTruthy()
        expect(wrapper.find('.guided-empty-state').exists()).toBe(false)
        pending = new Promise<Response>((resolve) => {
          resolveRead = resolve
        })
        await wrapper.get('.glossary-terms-empty--error button').trigger('click')
        await flushPromises()
        expect(wrapper.find('.guided-empty-state').exists()).toBe(false)
        expect(wrapper.findComponent({ name: 'MarketplaceLoadingRows' }).exists()).toBe(true)
        resolveRead(
          jsonResponse(
            collectionContext
              ? {
                  items: [],
                  total: 0,
                  owners: [],
                  letters: [],
                  status_counts: {},
                  kind_counts: {},
                  origin_counts: {},
                  used_in_counts: {},
                }
              : [],
          ),
        )
        await flushPromises()
        expect(wrapper.find('.glossary-terms-empty--error').exists()).toBe(false)
        expect(wrapper.find('.guided-empty-state').exists()).toBe(true)
      } finally {
        wrapper.unmount()
      }
    },
  )

  it('retains the no-matches state when a populated Glossary is filtered to zero terms', async () => {
    stubGlossaryDetailApi()
    const wrapper = mount(GlossaryDetailPage, { props: { glossaryId: 20, currentUser } })
    try {
      await flushPromises()
      await wrapper.get('#glossary-term-search').setValue('nomatch')
      expect(wrapper.find('.guided-empty-state').exists()).toBe(false)
      expect(wrapper.get('.glossary-terms-empty h3').text()).toBe(
        'No matching business terms found',
      )
      expect(wrapper.get('.glossary-terms-heading h2').text()).toContain('(1)')
      await wrapper.get('.glossary-terms-empty .secondary-button').trigger('click')
      expect(wrapper.findAll('tbody tr')).toHaveLength(0)
      expect(wrapper.get<HTMLInputElement>('#glossary-term-search').element.value).toBe('nomatch')
    } finally {
      wrapper.unmount()
    }
  })

  it('does not expose the edit action to a non-owner guest', async () => {
    vi.mocked(getEffectiveCapabilities).mockImplementation(async (resourceType) => ({
      resource_type: resourceType,
      edit: false,
      create: ['data_issue', 'business_term'].includes(resourceType),
      manage_relationships: false,
    }))
    stubGlossaryDetailApi()
    const wrapper = mount(GlossaryDetailPage, {
      props: {
        glossaryId: 20,
        currentUser: {
          id: 2,
          username: 'bob',
          firstname: 'Bob',
          lastname: 'Example',
          email: 'bob@example.com',
          is_disabled: false,
          roles_and_responsibilities: [],
          role: 'guest',
        },
      },
    })
    await flushPromises()

    await wrapper.get('.actions-trigger').trigger('click')
    expect(wrapper.find('[aria-label="Edit Customer glossary"]').exists()).toBe(false)
    expect(wrapper.find('[data-testid="report-glossary-issue"]').exists()).toBe(true)
    await wrapper.get('[data-action-scope="collection"] .actions-trigger').trigger('click')
    expect(
      wrapper.findAll('[role="menuitem"]').some((button) => button.text() === 'Add business term'),
    ).toBe(true)
    await wrapper.get('.glossary-transfer-menu__trigger').trigger('click')
    expect(
      wrapper.findAll('button').some((button) => button.text().includes('Import taxonomy')),
    ).toBe(false)
  })

  it('shows governance actions when the server grants exact-domain responsibility', async () => {
    vi.mocked(getEffectiveCapabilities).mockResolvedValue({
      resource_type: 'glossary',
      edit: true,
      manage_relationships: true,
      manage_ownership: false,
    })
    stubGlossaryDetailApi()
    const wrapper = mount(GlossaryDetailPage, {
      props: {
        glossaryId: 20,
        currentUser: {
          id: 2,
          username: 'bob',
          firstname: 'Bob',
          lastname: 'Example',
          email: 'bob@example.com',
          is_disabled: false,
          roles_and_responsibilities: [],
          role: 'guest',
        },
      },
    })
    await flushPromises()

    await wrapper.get('.actions-trigger').trigger('click')
    expect(wrapper.find('[aria-label="Edit Customer glossary"]').exists()).toBe(true)
  })

  it('clears status and alphabet filters while retaining the current search', async () => {
    const terms = [
      term,
      {
        ...term,
        id: 31,
        name: 'Capital',
        definition: 'Capital definition',
        status: 'draft' as const,
      },
      {
        ...term,
        id: 32,
        name: 'Credit',
        definition: 'Credit risk definition',
        status: 'published' as const,
      },
    ]
    stubGlossaryDetailApi(terms)
    const wrapper = mount(GlossaryDetailPage, { props: { glossaryId: 20, currentUser } })
    await flushPromises()

    expect(wrapper.findAll('tbody tr')).toHaveLength(3)
    await wrapper.get('input[type="checkbox"][value="published"]').setValue(true)
    await wrapper.get('button[aria-label="Filter terms by C"]').trigger('click')
    await wrapper.get('#glossary-term-search').setValue('risk')
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.get('tbody').text()).toContain('Credit')

    await wrapper.get('.marketplace-filter-panel__heading button').trigger('click')
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.get<HTMLInputElement>('#glossary-term-search').element.value).toBe('risk')
    expect(wrapper.get('button[aria-label="Filter terms by C"]').attributes('aria-pressed')).toBe(
      'false',
    )
  })

  it('paginates real results and returns to the first page when the letter changes', async () => {
    const terms = Array.from({ length: 12 }, (_, index) => ({
      ...term,
      id: 100 + index,
      name: `${String.fromCharCode(65 + index)} Term`,
    }))
    stubGlossaryDetailApi(terms)
    const wrapper = mount(GlossaryDetailPage, { props: { glossaryId: 20, currentUser } })
    await flushPromises()

    expect(wrapper.get('.glossary-results-footer').text()).toContain('Showing 1–10 of 12 terms')
    expect(wrapper.get('[aria-label="Previous page"]').attributes('disabled')).toBeDefined()
    expect(wrapper.get('[aria-label="Previous page"] svg').attributes('aria-hidden')).toBe('true')
    expect(wrapper.get('[aria-label="Next page"] svg').attributes('aria-hidden')).toBe('true')
    expect(wrapper.get('[aria-label="Page 1"]').attributes('aria-current')).toBe('page')
    await wrapper.get('[aria-label="Next page"]').trigger('click')
    expect(wrapper.get('.glossary-results-footer').text()).toContain('Showing 11–12 of 12 terms')
    expect(wrapper.get('[aria-label="Next page"]').attributes('disabled')).toBeDefined()
    expect(wrapper.get('[aria-label="Page 2"]').attributes('aria-current')).toBe('page')
    await wrapper.get('[aria-label="Previous page"]').trigger('click')
    expect(wrapper.get('.glossary-results-footer').text()).toContain('Showing 1–10 of 12 terms')
    await wrapper.get('[aria-label="Page 2"]').trigger('click')
    expect(wrapper.get('.glossary-results-footer').text()).toContain('Showing 11–12 of 12 terms')
    await wrapper.get('button[aria-label="Filter terms by C"]').trigger('click')
    expect(wrapper.get('.glossary-results-footer').text()).toContain('Showing 1–1 of 1 term')
    expect(wrapper.get('tbody').text()).toContain('C Term')
  })
})

it.each([false, true])(
  'hides and never mounts AI mapping for anonymous collection=%s',
  async (collectionContext) => {
    // Public catalogue readers cannot reach mapping setup through an initial or changed tab.
    stubGlossaryDetailApi()
    setAnonymousVisitor(true)
    const wrapper = mount(GlossaryDetailPage, {
      props: { glossaryId: 20, collectionContext, initialTab: 'ai-mapper' },
      global: { stubs: { AiMapperPanel: { template: '<div data-mapper />' } } },
    })
    try {
      await flushPromises()
      expect(wrapper.find('#glossary-ai-mapper-tab').exists()).toBe(false)
      expect(wrapper.find('[data-mapper]').exists()).toBe(false)
      expect(wrapper.get('#glossary-terms-tab').attributes('aria-selected')).toBe('true')
      await wrapper.setProps({ initialTab: 'graph' })
      await wrapper.setProps({ initialTab: 'ai-mapper' })
      expect(wrapper.find('[data-mapper]').exists()).toBe(false)
    } finally {
      wrapper.unmount()
      setAnonymousVisitor(false)
    }
  },
)
