import BusinessTermInformationCard from './BusinessTermInformationCard.vue'
import { setAnonymousVisitor } from '../../services/accessState'
import { directoryResponse } from '../../testUtils'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { User } from '../../services/auth'
import { relationship } from '../relationship/testData'
import BusinessTermDetailPage from './BusinessTermDetailPage.vue'
import ReportIssueDialog from '../data_issues/ReportIssueDialog.vue'
import { getEffectiveCapabilities } from '../../services/authorization'
import type { EffectiveCapabilities } from '../../services/generated/effective_capabilities'

enableAutoUnmount(afterEach)

const alice: User = {
  id: 1,
  username: 'alice',
  firstname: 'Alice',
  lastname: 'Example',
  email: 'alice@example.com',
  is_disabled: false,
  roles_and_responsibilities: [],
  role: 'guest',
}
const term = {
  id: 30,
  glossary_id: 20,
  current: true,
  version: 4,
  archived: false,
  name: 'Customer',
  definition: 'A person or organisation that holds a company product.',
  status: 'published' as const,
  business_term_owner_id: 1,
  published_revision_id: 80,
  working_revision_id: null,
  row_version: 3,
  created_at: '2024-10-02T10:24:00',
  updated_at: '2024-10-03T11:45:00',
}
const glossary = {
  id: 20,
  name: 'Customer glossary',
  description: 'Customer vocabulary',
  domain_id: 10,
  glossary_owner_id: 1,
  status: 'public' as const,
}
const domain = {
  id: 10,
  name: 'Finance',
  description: 'Finance data',
  functional_owner_id: 1,
  icon: 'database',
}

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

const revisions = [
  {
    id: 80,
    business_term_id: 30,
    revision_number: 4,
    parent_revision_id: 70,
    name: 'Customer',
    state: 'published',
    change_reason: 'Clarified',
    created_by_id: 1,
    created_at: '2024-10-03T10:00:00',
    published_by_id: 1,
    published_at: '2024-10-03T11:45:00',
  },
  {
    id: 70,
    business_term_id: 30,
    revision_number: 3,
    parent_revision_id: null,
    name: 'Client',
    state: 'superseded',
    change_reason: null,
    created_by_id: 1,
    created_at: '2024-10-02T10:00:00',
    published_by_id: 1,
    published_at: '2024-10-02T10:24:00',
  },
]

function stubDetailApi(user = alice) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, _init?: RequestInit) => {
    const path = String(input)
    if (path === '/api/business-terms/30') return jsonResponse(term)
    if (path === '/api/business-terms/30/reference-availability')
      return jsonResponse({ can_create_virtual_reference: false })
    if (path === '/api/business-terms/30/published') {
      return jsonResponse({ id: 80, properties: [{ name: 'Steward', value: 'Ann' }] })
    }
    if (path === '/api/business-terms/30/revisions') return jsonResponse(revisions)
    if (path === '/api/glossaries/20') return jsonResponse(glossary)
    if (path === '/api/domains/10') return jsonResponse(domain)
    const directory = directoryResponse(path, [user])
    if (directory) return directory
    if (path.startsWith('/api/business-terms/30/relationships')) return jsonResponse([])
    if (path === '/api/glossaries') return jsonResponse([glossary])
    if (path.startsWith('/api/glossaries/20/relationship-types')) return jsonResponse([])
    throw new Error(`Unexpected request: ${path}`)
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

// Source ownership and local Collection stewardship deliberately differ.
function referenceContext() {
  return {
    authoritative_concept: {
      id: 518,
      name: term.name,
      definition: term.definition,
      collection: { id: 40, name: 'Authoritative concepts' },
      data_domain: { id: 12, name: 'Customer' },
      owner: { id: 2, display_name: 'Eva Source' },
      status: 'published',
      published_version: 3,
    },
    local_context: {
      collection: { id: 20, name: glossary.name },
      data_domain: { id: 10, name: 'Banking' },
      collection_owner: { id: 1, display_name: 'Alice Example' },
    },
  }
}

afterEach(() => vi.unstubAllGlobals())

// Hold one response so navigation can finish before the previous term's work does.
function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason: Error) => void
  const promise = new Promise<T>((resolvePromise, rejectPromise) => {
    resolve = resolvePromise
    reject = rejectPromise
  })
  return { promise, resolve, reject }
}

// Give the destination distinct metadata so mixed term context is visible in assertions.
function stubNavigatingDetailApi() {
  const fetchMock = stubDetailApi()
  const original = fetchMock.getMockImplementation()!
  fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input)
    if (path === '/api/business-terms/31')
      return jsonResponse({
        ...term,
        id: 31,
        name: 'Policy',
        glossary_id: 21,
        business_term_owner_id: 2,
      })
    if (path === '/api/business-terms/31/published')
      return jsonResponse({ properties: [{ name: 'Current property', value: 'Policy property' }] })
    if (path === '/api/business-terms/31/revisions')
      return jsonResponse([
        { ...revisions[0], id: 81, business_term_id: 31, name: 'Policy history' },
      ])
    if (path === '/api/glossaries/21')
      return jsonResponse({
        ...glossary,
        id: 21,
        name: 'Policy glossary',
        domain_id: 11,
        glossary_owner_id: 2,
      })
    if (path === '/api/domains/11') return jsonResponse({ ...domain, id: 11, name: 'Insurance' })
    return original(input, init)
  })
  return fetchMock
}

describe('BusinessTermDetailPage', () => {
  it('shows published Address contexts in the Definition card with the critical source first', async () => {
    const api = stubDetailApi().getMockImplementation()!
    vi.stubGlobal('fetch', async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input)
      if (path === '/api/business-terms/30')
        return jsonResponse({ ...term, name: 'Address', kind: 'business_term' })
      if (path.startsWith('/api/business-terms/30/relationships')) {
        const context = {
          direction: 'incoming' as const,
          object_term_id: 30,
          object_name: 'Address',
          type_label: 'has',
        }
        return jsonResponse([
          relationship({ ...context, id: 1, subject_name: 'Company' }),
          relationship({ ...context, id: 2, subject_name: 'Customer', is_critical: true }),
          relationship({ ...context, id: 3, subject_name: 'Draft source', state: 'draft' }),
          relationship({ id: 4, object_name: 'Other target', is_critical: true }),
        ])
      }
      return api(input, init)
    })
    const wrapper = mount(BusinessTermDetailPage, { props: { termId: 30, currentUser: alice } })
    await flushPromises()

    const summary = wrapper.get('.business-term-content--overview .business-term-criticality')
    expect(summary.findAll('li').map((row) => row.text())).toEqual([
      expect.stringMatching(/Customer has Address.*Critical/),
      expect.stringMatching(/Company has Address.*Not designated critical/),
    ])
    expect(summary.get('a').attributes('href')).toBe('#business-terms/30/relationships')
  })

  it.each([true, false])(
    'renders the authoritative Term overview with a parent: %s',
    async (hasParent) => {
      const fetchMock = stubDetailApi()
      const original = fetchMock.getMockImplementation()!
      const usage = hasParent
        ? {
            business_object_count: 2,
            business_attribute_count: 5,
            data_product_count: 3,
            use_case_count: 4,
          }
        : {
            business_object_count: 0,
            business_attribute_count: 0,
            data_product_count: 0,
            use_case_count: 0,
          }
      let archived = false
      fetchMock.mockImplementation(async (input, init) => {
        if (String(input) === '/api/business-terms/30/archive') {
          archived = true
          return jsonResponse({ ...term, kind: 'business_term', archived, overview: null })
        }
        return String(input) === '/api/business-terms/30'
          ? jsonResponse({
              ...term,
              archived,
              kind: 'business_term',
              referenced_business_concept_id: null,
              parent: hasParent ? { id: 9, name: 'Customer parent', glossary_id: 20 } : null,
              overview: {
                collection: { id: 20, name: glossary.name },
                data_domain: { id: 10, name: domain.name },
                owner: { id: 1, display_name: 'Alice Example' },
                related_terms: hasParent
                  ? [{ id: 8, name: 'Customer status', glossary_id: 20 }]
                  : [],
                related_term_count: hasParent ? 6 : 0,
                usage,
              },
            })
          : original(input, init)
      })
      const wrapper = mount(BusinessTermDetailPage, { props: { termId: 30, currentUser: alice } })
      await flushPromises()
      expect(wrapper.get('.domains-hero__eyebrow').text()).toBe('Business Term')
      // Standard Terms navigate through their owning Glossary rather than the Business layer.
      expect(wrapper.get('.app-breadcrumb a[href="#glossary"]').text()).toBe('Glossaries')
      expect(wrapper.find('.app-breadcrumb a[href="#business-layer"]').exists()).toBe(false)
      expect(wrapper.get('.business-term-definition p').text()).toBe(term.definition)
      expect(wrapper.find('.business-definition-panel').exists()).toBe(false)
      expect(wrapper.find('.business-reference-information').exists()).toBe(false)
      const details = wrapper.get('.business-term-overview-card .business-term-overview-details')
      expect(details.findAll('dt').map((field) => field.text())).toContain('Glossary')
      expect(details.findAll('dt').map((field) => field.text())).not.toContain('Collection')
      expect(details.get('a[href="#glossary/20"]').text()).toBe(glossary.name)
      expect(details.get('a[href="#domains/10"]').text()).toBe(domain.name)
      expect(details.text()).toContain('Alice Example')
      expect(details.text()).not.toContain('Steward')
      if (hasParent) {
        expect(details.get('a[href="#business-terms/9"]').text()).toBe('Customer parent')
        expect(details.get('a[href="#business-terms/8"]').text()).toBe('Customer status')
        expect(details.get('a[href="#business-terms/30/relationships"]').text()).toBe(
          'View all (6)',
        )
      } else {
        expect(details.text()).toContain('Parent termNone')
        expect(details.text()).toContain('No published related terms.')
      }
      expect(wrapper.get('.business-term-information').text()).toContain('Published version4')
      expect(wrapper.get('.business-term-information .marketplace-status-badge').text()).toContain(
        'Published',
      )
      expect(
        wrapper
          .get('.business-term-usage')
          .findAll('dd')
          .map((row) => row.text()),
      ).toEqual(Object.values(usage).map(String))
      expect(wrapper.get('.business-term-related-content a[href="#glossary/20"]').text()).toContain(
        'View in glossary',
      )
      expect(wrapper.find('a[href="#business-terms/30/explorer"]').exists()).toBe(false)
      expect(wrapper.find('.business-term-glossary-information').exists()).toBe(false)
      expect(wrapper.get('.business-term-history-card').attributes('open')).toBeUndefined()
      expect(wrapper.get('.business-term-relationships-card').attributes('open')).toBeUndefined()
      await wrapper.get('.actions-trigger').trigger('click')
      expect(wrapper.get('.actions-dropdown').text()).toContain('Edit business term')
      expect(wrapper.get('.actions-dropdown').text()).toContain('Archive')
      expect(wrapper.get('.actions-dropdown').text()).toContain('Report an issue')
      await wrapper.get('.business-term-archive-button').trigger('click')
      await flushPromises()
      expect(wrapper.find('.business-term-overview-details').exists()).toBe(true)
      expect(wrapper.text()).toContain('This business term is archived')
      expect(wrapper.text()).not.toContain('Business Term overview information is unavailable.')
      expect(
        fetchMock.mock.calls.filter(([input]) => String(input) === '/api/business-terms/30'),
      ).toHaveLength(2)
    },
  )

  it('reports an unavailable native overview rather than fabricating zero usage', async () => {
    const fetchMock = stubDetailApi()
    const original = fetchMock.getMockImplementation()!
    fetchMock.mockImplementation(async (input, init) =>
      String(input) === '/api/business-terms/30'
        ? jsonResponse({ ...term, kind: 'business_term', overview: null })
        : original(input, init),
    )
    const wrapper = mount(BusinessTermDetailPage, { props: { termId: 30, currentUser: alice } })
    await flushPromises()
    expect(wrapper.text()).toContain('Business Term overview information is unavailable.')
    expect(wrapper.get('.business-term-usage').text()).toContain(
      'Usage information is unavailable.',
    )
    expect(wrapper.get('.business-term-usage').findAll('dd')).toHaveLength(0)
  })

  it.each([
    ['business_object', 'An insurance customer with an active policy.'],
    ['business_attribute', 'The identifier used in this Collection.\nKeep leading zeroes.'],
    ['business_object', term.definition],
  ] as const)(
    'compares the original and saved local definition for a referenced %s',
    async (kind, localDefinition) => {
      const fetchMock = stubDetailApi()
      const original = fetchMock.getMockImplementation()!
      fetchMock.mockImplementation(async (input, init) =>
        String(input) === '/api/business-terms/30'
          ? jsonResponse({
              ...term,
              kind,
              is_imported: true,
              referenced_business_concept_id: 518,
              source_collection: { id: 40, name: 'Authoritative concepts' },
              definition: localDefinition,
              original_definition: term.definition,
              reference_definition: localDefinition,
              ...referenceContext(),
            })
          : original(input, init),
      )
      const wrapper = mount(BusinessTermDetailPage, {
        props: { termId: 30, currentUser: alice },
      })
      await flushPromises()
      const comparison = wrapper.get('.business-term-definition-comparison')
      expect(comparison.findAll('h3').map((label) => label.text())).toEqual([
        'Original definition (authoritative)',
        'Local definition (domain-specific)',
      ])
      expect(
        comparison.findAll('.business-definition-panel__text').map((text) => text.text()),
      ).toEqual([term.definition, localDefinition])
      expect(comparison.get('a[href="#business-terms/518"]').text()).toBe('View original item')
      expect(comparison.get('a[href="#business-layer/collections/40"]').text()).toBe(
        'Authoritative concepts',
      )
      expect(comparison.get('a[href="#business-layer/collections/20"]').text()).toBe(glossary.name)
      expect(comparison.text()).toContain('Eva Source')
      expect(comparison.text()).toContain('Collection ownerAlice Example')
      expect(comparison.text()).toContain('3 (published)')
      expect(comparison.text()).toContain('Not independently versioned')
      expect(wrapper.get('.business-reference-badge').text()).toContain('Imported reference')
      expect(wrapper.get('.business-reference-information').text()).toContain(
        'ID (this reference)30',
      )
      expect(wrapper.get('.business-reference-information').text()).toContain('References518')
      await wrapper.get('.actions-trigger').trigger('click')
      const actions = wrapper.get('.actions-dropdown')
      expect(actions.text()).toContain('View original item')
      expect(actions.text()).toContain('Remove from this collection')
      expect(actions.text()).toContain('Report an issue')
      expect(actions.text()).not.toContain('Edit business term')
      expect(actions.text()).not.toContain('Archive')
      expect(actions.text()).not.toContain('Create virtual reference')
      await wrapper.get('.business-local-definition-edit').trigger('click')
      expect(wrapper.emitted('edit')).toEqual([[30]])
      expect(
        fetchMock.mock.calls.some(([input]) => String(input) === '/api/business-terms/518'),
      ).toBe(false)
    },
  )

  it.each([null, '', '  '])(
    'shows the empty local panel for local definition %s',
    async (localDefinition) => {
      const fetchMock = stubDetailApi()
      const original = fetchMock.getMockImplementation()!
      fetchMock.mockImplementation(async (input, init) =>
        String(input) === '/api/business-terms/30'
          ? jsonResponse({
              ...term,
              kind: 'business_attribute',
              is_imported: true,
              referenced_business_concept_id: 518,
              reference_definition: localDefinition,
              original_definition: term.definition,
              ...referenceContext(),
            })
          : original(input, init),
      )
      const wrapper = mount(BusinessTermDetailPage, {
        props: { termId: 30, currentUser: alice },
      })
      await flushPromises()
      expect(wrapper.find('.business-term-definition-comparison').exists()).toBe(true)
      expect(wrapper.get('.business-definition-panel__empty').text()).toContain(
        'No local definition has been provided.',
      )
      expect(wrapper.findAll('.business-definition-panel__text')).toHaveLength(1)
      expect(wrapper.get('.business-local-definition-edit').text()).toBe('Add local definition')
    },
  )

  it.each(['business_term', 'business_object', 'business_attribute'] as const)(
    'shows a clean single definition and no reference metadata for native %s',
    async (kind) => {
      const fetchMock = stubDetailApi()
      const original = fetchMock.getMockImplementation()!
      fetchMock.mockImplementation(async (input, init) =>
        String(input) === '/api/business-terms/30'
          ? jsonResponse({ ...term, kind })
          : original(input, init),
      )
      const wrapper = mount(BusinessTermDetailPage, { props: { termId: 30, currentUser: alice } })
      await flushPromises()
      expect(wrapper.get('.business-term-definition p').text()).toBe(term.definition)
      expect(wrapper.find('.business-term-definition-comparison').exists()).toBe(false)
      expect(wrapper.find('.business-reference-information').exists()).toBe(false)
      expect(wrapper.find('.business-reference-badge').exists()).toBe(false)
      // Business layer pages keep context beside the summary and give relationships room to scan.
      if (kind !== 'business_term') {
        const summary = wrapper.get('.business-concept-summary')
        expect(summary.get('#business-term-details-title').text()).toBe('Details')
        const sidebar = wrapper.get('.business-term-page__sidebar')
        expect(sidebar.get('#business-term-information-title').text()).toBe(
          kind === 'business_object' ? 'Object information' : 'Attribute information',
        )
        expect(sidebar.get('#business-term-glossary-information-title').text()).toBe(
          'Collection information',
        )
        const fullWidth = wrapper.get('.business-term-page__after-details')
        expect(fullWidth.find('[aria-label="Outgoing relationships"]').exists()).toBe(true)
        expect(fullWidth.find('[aria-label="Incoming relationships"]').exists()).toBe(true)
        expect(fullWidth.text()).toContain('About criticality on relationships')
        expect(fullWidth.text()).toContain('Comments')
      } else {
        expect(wrapper.find('.business-term-page__after-details').exists()).toBe(false)
      }
    },
  )

  it('keeps a dependency-protected reference and reports the removal conflict', async () => {
    const fetchMock = stubDetailApi()
    const original = fetchMock.getMockImplementation()!
    fetchMock.mockImplementation(async (input, init) => {
      if (String(input) === '/api/business-terms/30')
        return jsonResponse({
          ...term,
          kind: 'business_attribute',
          referenced_business_concept_id: 518,
          ...referenceContext(),
        })
      if (String(input) === '/api/business-terms/30/reference') {
        expect(init?.method).toBe('DELETE')
        expect(init?.headers).toMatchObject({ 'If-Match': '"3"' })
        return new Response(
          JSON.stringify({
            detail:
              'The imported reference is used by catalogue records or retained review history',
          }),
          { status: 409 },
        )
      }
      return original(input, init)
    })
    const wrapper = mount(BusinessTermDetailPage, {
      props: { termId: 30, currentUser: alice },
      attachTo: document.body,
    })
    await flushPromises()
    await wrapper.get('.actions-trigger').trigger('click')
    await wrapper.get('.business-reference-remove').trigger('click')
    await flushPromises()
    const dialog = wrapper.findComponent({ name: 'MarketplaceConfirmationDialog' })
    expect(dialog.props('open')).toBe(true)
    dialog.vm.$emit('decide', false)
    await flushPromises()
    expect(fetchMock.mock.calls.some(([input]) => String(input).endsWith('/reference'))).toBe(false)
    expect(document.activeElement).toBe(wrapper.get('.actions-trigger').element)
    dialog.vm.$emit('decide', true)
    await flushPromises()
    expect(wrapper.text()).toContain('used by catalogue records')
    expect(wrapper.get('h1').text()).toBe(term.name)
  })

  it.each([true, false])(
    'only offers reference removal with local management rights: %s',
    async (allowed) => {
      const capabilities = vi.mocked(getEffectiveCapabilities)
      const previous = capabilities.getMockImplementation()!
      capabilities.mockResolvedValue({ resource_type: 'business_term', read: true, edit: allowed })
      const fetchMock = stubDetailApi()
      const original = fetchMock.getMockImplementation()!
      fetchMock.mockImplementation(async (input, init) => {
        if (String(input) === '/api/business-terms/30')
          return jsonResponse({
            ...term,
            kind: 'business_attribute',
            referenced_business_concept_id: 518,
            ...referenceContext(),
          })
        if (String(input) === '/api/business-terms/30/reference')
          return new Response(null, { status: 204 })
        return original(input, init)
      })
      const originalHash = window.location.hash
      try {
        const wrapper = mount(BusinessTermDetailPage, {
          props: { termId: 30, currentUser: alice },
        })
        await flushPromises()
        await wrapper.get('.actions-trigger').trigger('click')
        expect(wrapper.find('.business-reference-remove').exists()).toBe(allowed)
        expect(wrapper.find('.business-local-definition-edit').exists()).toBe(allowed)
        expect(wrapper.get('.actions-dropdown').text()).toContain('View original item')
        if (allowed) {
          await wrapper.get('.business-reference-remove').trigger('click')
          await flushPromises()
          wrapper.findComponent({ name: 'MarketplaceConfirmationDialog' }).vm.$emit('decide', true)
          await flushPromises()
          expect(window.location.hash).toBe('#business-layer/collections/20')
        }
      } finally {
        capabilities.mockImplementation(previous)
        window.location.hash = originalHash
      }
    },
  )

  it('focuses the created reference when no other source actions remain', async () => {
    const capabilities = vi.mocked(getEffectiveCapabilities)
    const previous = capabilities.getMockImplementation()!
    capabilities.mockResolvedValue({ resource_type: 'business_term', read: true })
    try {
      const fetchMock = stubDetailApi()
      const original = fetchMock.getMockImplementation()!
      let available = true
      fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
        if (String(input) === '/api/business-terms/30')
          return jsonResponse({ ...term, kind: 'business_attribute' })
        if (String(input) === '/api/business-terms/30/reference-availability')
          return jsonResponse({ can_create_virtual_reference: available })
        return original(input, init)
      })
      const wrapper = mount(BusinessTermDetailPage, {
        props: { termId: 30, currentUser: alice },
        attachTo: document.body,
        global: { stubs: { TermRelationshipsSection: true, VirtualReferenceDialog: true } },
      })
      await flushPromises()
      await wrapper.get('.actions-trigger').trigger('click')
      await wrapper
        .findAll('button')
        .find((button) => button.text() === 'Create virtual reference')!
        .trigger('click')
      await flushPromises()
      available = false
      wrapper
        .findComponent({ name: 'VirtualReferenceDialog' })
        .vm.$emit('created', { ...term, id: 400 }, { id: 21, name: 'Insurance' })
      await flushPromises()
      expect(wrapper.find('.actions-trigger').exists()).toBe(false)
      expect(document.activeElement).toBe(wrapper.get('a[href="#business-terms/400"]').element)
    } finally {
      capabilities.mockImplementation(previous)
    }
  })

  it('rechecks virtual reference eligibility when an archived Business Object is restored', async () => {
    const fetchMock = stubDetailApi()
    const original = fetchMock.getMockImplementation()!
    fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input) === '/api/business-terms/30')
        return jsonResponse({ ...term, kind: 'business_object', archived: true })
      if (String(input) === '/api/business-terms/30/restore')
        return jsonResponse({ ...term, kind: 'business_object', archived: false })
      if (String(input) === '/api/business-terms/30/reference-availability')
        return jsonResponse({ can_create_virtual_reference: true })
      return original(input, init)
    })
    const wrapper = mount(BusinessTermDetailPage, {
      props: { termId: 30, currentUser: alice },
      global: { stubs: { TermRelationshipsSection: true } },
    })
    await flushPromises()
    await wrapper.get('.actions-trigger').trigger('click')
    expect(wrapper.text()).not.toContain('Create virtual reference')
    await wrapper.get('.business-term-archive-button').trigger('click')
    await flushPromises()
    await wrapper.get('.actions-trigger').trigger('click')
    expect(wrapper.text()).toContain('Create virtual reference')
  })

  it('confirms creation, refreshes source availability and restores focus after the reload', async () => {
    const fetchMock = stubDetailApi()
    const original = fetchMock.getMockImplementation()!
    let available = true
    fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input) === '/api/business-terms/30')
        return jsonResponse({ ...term, kind: 'business_attribute' })
      if (String(input) === '/api/business-terms/30/reference-availability')
        return jsonResponse({ can_create_virtual_reference: available })
      return original(input, init)
    })
    const wrapper = mount(BusinessTermDetailPage, {
      props: { termId: 30, currentUser: alice },
      attachTo: document.body,
      global: { stubs: { TermRelationshipsSection: true, VirtualReferenceDialog: true } },
    })
    await flushPromises()
    await wrapper.get('.actions-trigger').trigger('click')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Create virtual reference')!
      .trigger('click')
    await flushPromises()
    available = false
    wrapper
      .findComponent({ name: 'VirtualReferenceDialog' })
      .vm.$emit('created', { ...term, id: 400 }, { id: 21, name: 'Insurance' })
    await flushPromises()
    expect(wrapper.findComponent({ name: 'VirtualReferenceDialog' }).exists()).toBe(false)
    expect(wrapper.get('[role="status"]').text()).toContain(
      'Virtual reference created in Insurance.',
    )
    expect(wrapper.get('a[href="#business-terms/400"]').text()).toBe('View virtual reference')
    expect(document.activeElement).toBe(wrapper.get('.actions-trigger').element)
    expect(
      fetchMock.mock.calls.filter(([input]) => String(input).endsWith('/reference-availability')),
    ).toHaveLength(2)
    await wrapper.get('.actions-trigger').trigger('click')
    expect(wrapper.text()).not.toContain('Create virtual reference')
    expect(wrapper.text()).toContain('Archive')
    expect(wrapper.text()).toContain('Report an issue')
  })

  it('does not carry reference availability or its open dialog across navigation', async () => {
    const fetchMock = stubNavigatingDetailApi()
    const original = fetchMock.getMockImplementation()!
    const pending = deferred<Response>()
    fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input) === '/api/business-terms/30')
        return jsonResponse({ ...term, kind: 'business_object' })
      if (String(input) === '/api/business-terms/30/reference-availability') return pending.promise
      return original(input, init)
    })
    const wrapper = mount(BusinessTermDetailPage, {
      props: { termId: 30, currentUser: alice },
      global: { stubs: { TermRelationshipsSection: true, VirtualReferenceDialog: true } },
    })
    await flushPromises()
    await wrapper.setProps({ termId: 31 })
    await flushPromises()
    pending.resolve(jsonResponse({ can_create_virtual_reference: true }))
    await flushPromises()
    await wrapper.get('.actions-trigger').trigger('click')
    expect(wrapper.get('h1').text()).toBe('Policy')
    expect(wrapper.text()).not.toContain('Create virtual reference')
    expect(wrapper.findComponent({ name: 'VirtualReferenceDialog' }).exists()).toBe(false)
  })

  it.each([
    ['business_object', false, false, true, true],
    ['business_attribute', false, false, true, true],
    ['business_term', false, false, true, false],
    ['business_object', true, false, true, false],
    ['business_attribute', true, false, true, false],
    ['business_attribute', false, true, true, false],
    ['business_object', false, false, false, false],
  ] as const)(
    'gates virtual reference action for %s (imported %s, archived %s, targets %s)',
    async (kind, is_imported, archived, available, visible) => {
      const fetchMock = stubDetailApi()
      const original = fetchMock.getMockImplementation()!
      fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
        if (String(input) === '/api/business-terms/30')
          return jsonResponse({
            ...term,
            kind,
            is_imported,
            archived,
            referenced_business_concept_id: is_imported ? 518 : null,
            ...(is_imported ? referenceContext() : {}),
          })
        if (String(input) === '/api/business-terms/30/reference-availability')
          return jsonResponse({ can_create_virtual_reference: available })
        return original(input, init)
      })
      const wrapper = mount(BusinessTermDetailPage, {
        props: { termId: 30, currentUser: alice },
        global: { stubs: { TermRelationshipsSection: true, VirtualReferenceDialog: true } },
      })
      await flushPromises()
      await wrapper.get('.actions-trigger').trigger('click')
      expect(wrapper.find('.business-term-edit-button').exists()).toBe(!is_imported)
      const action = wrapper
        .findAll('button')
        .find((button) => button.text() === 'Create virtual reference')
      expect(!!action).toBe(visible)
      if (action) {
        await action.trigger('click')
        await flushPromises()
        expect(wrapper.findComponent({ name: 'VirtualReferenceDialog' }).exists()).toBe(true)
      }
    },
  )

  it.each([
    ['business_term', 'glossary'],
    ['business_object', 'business-layer'],
    ['business_attribute', 'business-layer'],
    [undefined, 'glossary'],
  ] as const)('uses the correct hero family for kind %s', async (kind, family) => {
    const fetchMock = stubDetailApi()
    const original = fetchMock.getMockImplementation()!
    fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) =>
      String(input) === '/api/business-terms/30'
        ? jsonResponse({ ...term, kind })
        : original(input, init),
    )
    const wrapper = mount(BusinessTermDetailPage, {
      props: { termId: 30, currentUser: alice },
      global: { stubs: { TermRelationshipsSection: true } },
    })
    await flushPromises()

    expect(wrapper.get('.business-term-page > .entity-hero').attributes('data-hero-family')).toBe(
      family,
    )
    expect(wrapper.get('.marketplace-page-header').attributes('data-hero-family')).toBe(family)
    expect(
      wrapper
        .get('.marketplace-page-header__leading .entity-hero-icon')
        .attributes('data-entity-type'),
    ).toBe(family === 'glossary' ? 'glossary' : kind)
    expect(wrapper.find('.domains-hero__description').exists()).toBe(false)
    expect(wrapper.get('.app-breadcrumb').text()).toContain(glossary.name)
    // Objects and Attributes retain their Collection route while Terms use the Glossary route.
    expect(
      wrapper
        .find(
          `.app-breadcrumb a[href="${family === 'glossary' ? '#glossary' : '#business-layer'}"]`,
        )
        .exists(),
    ).toBe(true)
  })

  // Every stage must ignore both late data and late errors from the previous term.
  describe.each(['success', 'failure'] as const)('late response %s', (outcome) => {
    it.each([
      '/api/business-terms/30',
      '/api/business-terms/30/published',
      '/api/business-terms/30/revisions',
      '/api/glossaries/20',
      '/api/users/identities',
      '/api/domains/10',
    ])('ignores stale %s after navigating', async (blockedPath) => {
      const fetchMock = stubNavigatingDetailApi()
      const original = fetchMock.getMockImplementation()!
      const pending = deferred<Response>()
      let blocked = false
      fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
        // Delay the old load only; the new owner directory must remain independently readable.
        if (String(input).split('?')[0] === '/api/users/identities' && blocked)
          return jsonResponse([{ ...alice, id: 2, firstname: 'Bob', username: 'bob' }])
        if (String(input).split('?')[0] === blockedPath && !blocked) {
          blocked = true
          return pending.promise
        }
        return original(input, init)
      })
      const wrapper = mount(BusinessTermDetailPage, {
        props: { termId: 30, currentUser: alice },
        global: { stubs: { TermRelationshipsSection: true } },
      })
      await flushPromises()
      expect(blocked).toBe(true)
      await wrapper.setProps({ termId: 31 })
      await flushPromises()
      const destination = wrapper.text()
      expect(destination).toContain('Policy glossary')
      expect(destination).toContain('Insurance')
      expect(destination).toContain('Policy property')
      expect(destination).toContain('Policy history')
      if (blockedPath === '/api/users/identities') expect(destination).toContain('Bob Example')

      if (outcome === 'failure') pending.reject(new Error('Old term unavailable'))
      else pending.resolve(await original(blockedPath, undefined))
      await flushPromises()
      expect(wrapper.get('h1').text()).toBe('Policy')
      expect(wrapper.text()).toBe(destination)
    })

    it.each(['archive', 'restore'] as const)(
      'ignores a stale %s response after navigating',
      async (action) => {
        // Completing a decision for the previous term must not replace the destination.
        const fetchMock = stubNavigatingDetailApi()
        const original = fetchMock.getMockImplementation()!
        const pending = deferred<Response>()
        fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
          const path = String(input)
          if (path === '/api/business-terms/30')
            return jsonResponse({ ...term, archived: action === 'restore' })
          if (path === `/api/business-terms/30/${action}`) return pending.promise
          return original(input, init)
        })
        const wrapper = mount(BusinessTermDetailPage, {
          props: { termId: 30, currentUser: alice },
          global: { stubs: { TermRelationshipsSection: true } },
        })
        await flushPromises()
        await wrapper.get('.actions-trigger').trigger('click')
        await wrapper.get('.business-term-archive-button').trigger('click')
        await flushPromises()
        await wrapper.get('.actions-trigger').trigger('click')
        expect(wrapper.get('.business-term-archive-button').attributes('disabled')).toBeDefined()
        await wrapper.setProps({ termId: 31 })
        await flushPromises()
        const destination = wrapper.text()
        expect(wrapper.get('h1').text()).toBe('Policy')
        await wrapper.get('.actions-trigger').trigger('click')
        expect(wrapper.get('.business-term-archive-button').attributes('disabled')).toBeUndefined()
        await wrapper.get('.actions-trigger').trigger('click')
        if (outcome === 'failure') pending.reject(new Error('Old decision unavailable'))
        else pending.resolve(jsonResponse({ ...term, archived: action === 'archive' }))
        await flushPromises()
        expect(wrapper.text()).toBe(destination)
      },
    )

    it('ignores stale permissions after navigating', async () => {
      stubNavigatingDetailApi()
      const pending = deferred<EffectiveCapabilities>()
      vi.mocked(getEffectiveCapabilities)
        .mockImplementationOnce(() => pending.promise)
        .mockResolvedValue({
          resource_type: 'business_term',
          edit: false,
          archive: false,
          restore: false,
          manage_relationships: false,
        })
      const wrapper = mount(BusinessTermDetailPage, {
        props: { termId: 30, currentUser: alice },
        global: { stubs: { TermRelationshipsSection: true } },
      })
      await flushPromises()
      await wrapper.setProps({ termId: 31 })
      await flushPromises()
      const destination = wrapper.text()
      if (outcome === 'failure') pending.reject(new Error('Old permissions unavailable'))
      else
        pending.resolve({
          resource_type: 'business_term',
          edit: true,
          archive: true,
          manage_relationships: true,
        })
      await flushPromises()
      expect(wrapper.text()).toBe(destination)
      expect(wrapper.find('.business-term-edit-button').exists()).toBe(false)
      expect(wrapper.find('.business-term-archive-button').exists()).toBe(false)
    })
  })

  it('does not clear the destination loading state when an older term fails', async () => {
    const oldTerm = deferred<Response>()
    const nextTerm = deferred<Response>()
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) =>
        String(input) === '/api/business-terms/30' ? oldTerm.promise : nextTerm.promise,
      ),
    )
    const wrapper = mount(BusinessTermDetailPage, {
      props: { termId: 30, currentUser: alice },
      global: { stubs: { TermRelationshipsSection: true } },
    })
    await wrapper.setProps({ termId: 31 })
    oldTerm.reject(new Error('Old term unavailable'))
    await flushPromises()
    expect(wrapper.get('[role="status"]').text()).toContain('Loading business term')
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    nextTerm.reject(new Error('Current term unavailable'))
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Business term could not be loaded')
  })

  it('stops following up a term response after leaving the page', async () => {
    const pending = deferred<Response>()
    const fetchMock = vi.fn(() => pending.promise)
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(BusinessTermDetailPage, { props: { termId: 30, currentUser: alice } })
    wrapper.unmount()
    pending.resolve(jsonResponse(term))
    await flushPromises()
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(getEffectiveCapabilities).not.toHaveBeenCalled()
  })

  it('presents actual term metadata, shared glossary context, and the existing edit action', async () => {
    const fetchMock = stubDetailApi()
    const wrapper = mount(BusinessTermDetailPage, { props: { termId: 30, currentUser: alice } })
    await flushPromises()

    expect(wrapper.get('h1').text()).toBe('Customer')
    expect(wrapper.get('.entity-hero').attributes('data-hero-variant')).toBe('neutral')
    expect(wrapper.get('.entity-hero').attributes('data-hero-family')).toBe('glossary')
    expect(wrapper.get('.entity-hero').attributes('data-entity-emphasis')).toBe('detail')
    expect(wrapper.get('.entity-hero').classes()).toContain('entity-hero--bleed')
    expect(wrapper.get('.app-breadcrumb--overlay').attributes('data-breadcrumb-placement')).toBe(
      'integrated',
    )
    expect(wrapper.get('.marketplace-page-header').attributes('data-header-variant')).toBe('banner')
    expect(wrapper.find('.container.page-header--hero.page-header--browse').exists()).toBe(true)
    expect(wrapper.get('.entity-hero-icon').classes()).toEqual(
      expect.arrayContaining(['entity-icon--xl', 'entity-icon--soft']),
    )
    expect(wrapper.find('.marketplace-page-frame__content').exists()).toBe(true)
    const layout = wrapper.get('.marketplace-detail-layout')
    expect(wrapper.get('.business-term-tabs').element.nextElementSibling).toBe(layout.element)
    expect(layout.find('.business-term-tabs').exists()).toBe(false)
    expect(wrapper.findAll('h1')).toHaveLength(1)
    expect(wrapper.find('.marketplace-brand-statement').exists()).toBe(false)
    expect(wrapper.text()).toContain('Customer glossary')
    expect(wrapper.text()).toContain('Published')
    expect(wrapper.get('.business-term-definition').text()).toContain(term.definition)
    expect(wrapper.get('.business-term-details-grid').text()).toContain('Alice Example')
    expect(wrapper.get('.business-term-details-grid').text()).toContain('Published version4')
    expect(wrapper.find('#business-term-additional-title').exists()).toBe(false)
    expect(wrapper.text()).not.toContain('About this business term')
    expect(
      wrapper.get('#business-term-properties-title').element.parentElement?.textContent,
    ).toContain('Steward')
    const history = wrapper.get('.business-term-history').text()
    expect(history).toContain('Version 4')
    expect(history).toContain('Client')
    expect(history).toContain('superseded')
    expect(
      wrapper.get('#business-term-information-title').element.parentElement?.textContent,
    ).toContain('02 Oct 2024')
    expect(wrapper.get('.business-term-glossary-information').text()).toContain('Finance')
    expect(wrapper.get('.business-term-glossary-information').text()).toContain('Public')
    expect(
      wrapper.get('.business-term-glossary-information .business-term-person').text(),
    ).toContain('Alice Example')
    expect(wrapper.get('.actions-trigger').text()).toBe('Actions')
    await wrapper.get('.actions-trigger').trigger('click')
    expect(wrapper.get('.business-term-edit-button').text()).toContain('Edit business term')
    expect(wrapper.get('[data-testid="report-business-term-issue"]').text()).toBe('Report an issue')
    expect(wrapper.text()).not.toContain('archived')
    expect(wrapper.text()).toContain('This term has no outgoing relationships.')
    expect(wrapper.find('[role="tablist"]').exists()).toBe(false)
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/domains/10',
      expect.objectContaining({ method: 'GET' }),
    )

    await wrapper.get('.business-term-edit-button').trigger('click')
    expect(wrapper.emitted('edit')).toEqual([[30]])
  })

  it('hides editing from a user who is neither the owner nor an admin', async () => {
    vi.mocked(getEffectiveCapabilities).mockResolvedValueOnce({
      resource_type: 'business_term',
      edit: false,
      archive: false,
      restore: false,
      manage_relationships: false,
    })
    const bob = { ...alice, id: 2, username: 'bob', firstname: 'Bob' }
    stubDetailApi(bob)
    const wrapper = mount(BusinessTermDetailPage, {
      props: { termId: 30, currentUser: bob },
    })
    await flushPromises()

    expect(wrapper.find('.business-term-edit-button').exists()).toBe(false)
    await wrapper.get('.actions-trigger').trigger('click')
    expect(wrapper.find('[data-testid="report-business-term-issue"]').exists()).toBe(true)
    wrapper.unmount()

    const administrator = { ...bob, role: 'admin' as const }
    stubDetailApi(alice)
    const adminWrapper = mount(BusinessTermDetailPage, {
      props: { termId: 30, currentUser: administrator },
    })
    await flushPromises()

    await adminWrapper.get('.actions-trigger').trigger('click')
    expect(adminWrapper.find('.business-term-edit-button').exists()).toBe(true)
  })

  it('opens an issue report for the Business Term and its Glossary Data Domain', async () => {
    // A reader can report a definition concern without changing the term or its revision history.
    stubDetailApi()
    const wrapper = mount(BusinessTermDetailPage, { props: { termId: 30, currentUser: alice } })
    await flushPromises()
    await wrapper.get('.actions-trigger').trigger('click')
    await wrapper.get('[data-testid="report-business-term-issue"]').trigger('click')
    const dialog = wrapper.getComponent(ReportIssueDialog)
    expect(dialog.props('subject')).toEqual({
      subject_type: 'business_term',
      subject_id: 30,
      role: 'PRIMARY',
    })
    expect(dialog.props('subjectName')).toBe('Customer')
    expect(dialog.props('domainId')).toBe(10)
    expect(dialog.props('domainName')).toBe('Finance')
    expect(dialog.text()).toContain('Business term')
  })

  it('tells managers that a working draft exists while showing the published definition', async () => {
    const fetchMock = stubDetailApi()
    const draftTerm = { ...term, working_revision_id: 90 }
    const original = fetchMock.getMockImplementation()!
    fetchMock.mockImplementation(async (input: RequestInfo | URL) =>
      String(input) === '/api/business-terms/30'
        ? jsonResponse(draftTerm)
        : original(input, undefined),
    )
    const wrapper = mount(BusinessTermDetailPage, { props: { termId: 30, currentUser: alice } })
    await flushPromises()

    expect(wrapper.get('.business-term-notice').text()).toContain('A working draft exists')
    expect(wrapper.get('.business-term-definition').text()).toContain(term.definition)
    expect(wrapper.find('input:not([type="checkbox"])').exists()).toBe(false)
  })

  it('archives a term without removing its history', async () => {
    const fetchMock = stubDetailApi()
    const wrapper = mount(BusinessTermDetailPage, { props: { termId: 30, currentUser: alice } })
    await flushPromises()
    const original = fetchMock.getMockImplementation()!
    fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) =>
      String(input) === '/api/business-terms/30/archive'
        ? jsonResponse({ ...term, archived: true, row_version: 4 })
        : original(input, init),
    )
    await wrapper.get('.actions-trigger').trigger('click')
    await wrapper.get('.business-term-archive-button').trigger('click')
    await flushPromises()

    const archiveCall = fetchMock.mock.calls.find(([path]) => String(path).endsWith('/archive'))!
    expect((archiveCall[1] as RequestInit).headers).toMatchObject({ 'If-Match': '"3"' })
    expect(wrapper.text()).toContain('This business term is archived')
    await wrapper.get('.actions-trigger').trigger('click')
    expect(wrapper.get('.business-term-archive-button').text()).toBe('Restore')
    expect(wrapper.get('.business-term-history').text()).toContain('Version 4')
  })
})

it('renders the Business Object Explorer for an anonymous reader', async () => {
  // Public Business concepts use the same graph component without requiring a current account.
  stubDetailApi()
  const fallback = fetch
  vi.stubGlobal(
    'fetch',
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input).replace('/api/public/', '/api/')
      if (path === '/api/business-terms/30/properties') return Promise.resolve(jsonResponse([]))
      return path === '/api/business-terms/30'
        ? Promise.resolve(jsonResponse({ ...term, kind: 'business_object' }))
        : fallback(path, init)
    }),
  )
  setAnonymousVisitor(true)
  const wrapper = mount(BusinessTermDetailPage, {
    props: { termId: 30, explorer: true },
    global: { stubs: { DataExplorer: { template: '<div data-public-explorer />' } } },
  })
  try {
    await flushPromises()
    expect(wrapper.find('[data-public-explorer]').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('Sign in to explore')
  } finally {
    wrapper.unmount()
    setAnonymousVisitor(false)
  }
})

it('keeps Business Term times local and omits unavailable audit labels', () => {
  // The card retains British date formatting but displays the viewer's local time.
  const instant = '2026-01-01T00:15:00Z'
  const wrapper = mount(BusinessTermInformationCard, {
    props: {
      term: { ...term, parent_id: null, parent: null, created_at: instant, updated_at: '' },
    },
  })
  expect(wrapper.text()).toContain(
    new Intl.DateTimeFormat('en-GB', {
      day: '2-digit',
      month: 'short',
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    }).format(new Date(instant)),
  )
  expect(wrapper.text()).not.toContain('Updated')
  wrapper.unmount()
})
