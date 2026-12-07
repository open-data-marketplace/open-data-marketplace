import { directoryResponse } from '../../testUtils'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { User } from '../../services/auth'
import DataProductBusinessContext from './DataProductBusinessContext.vue'

const user: User = {
  id: 2,
  username: 'term-owner',
  firstname: 'Term',
  lastname: 'Owner',
  email: 'term-owner@example.com',
  is_disabled: false,
  roles_and_responsibilities: [],
  role: 'guest',
}
const terms = [
  {
    id: 11,
    glossary_id: 4,
    archived: false,
    name: 'Customer',
    definition: 'A person or organization that buys products.',
    status: 'published' as const,
    business_term_owner_id: user.id,
    current: true,
    version: 1,
    published_revision_id: 101,
    working_revision_id: null,
    row_version: 1,
    created_at: '2026-10-15T12:00:00',
    updated_at: '2026-10-15T12:00:00',
  },
  {
    id: 12,
    glossary_id: 4,
    archived: false,
    name: 'Customer ID',
    definition: 'A unique identifier for a customer.',
    status: 'published' as const,
    business_term_owner_id: user.id,
    current: true,
    version: 1,
    published_revision_id: 102,
    working_revision_id: null,
    row_version: 1,
    created_at: '2026-10-15T12:00:00',
    updated_at: '2026-10-15T12:00:00',
  },
]
const glossary = {
  id: 4,
  name: 'Core glossary',
  description: '',
  domain_id: 1,
  glossary_owner_id: user.id,
}
const link = {
  id: 21,
  data_product_id: 30,
  business_term_id: terms[0].id,
  business_term_name: terms[0].name,
  business_term_definition: terms[0].definition,
  glossary_id: terms[0].glossary_id,
  state: 'draft' as const,
  pending_retirement: false,
  introduced_revision_id: null,
  retired_revision_id: null,
  created_by_user_id: user.id,
  updated_by_user_id: user.id,
  row_version: 1,
  created_at: '2026-10-15T12:00:00',
  updated_at: '2026-10-15T12:00:00',
}

afterEach(() => vi.unstubAllGlobals())

describe('DataProductBusinessContext', () => {
  it('filters terms and links a selected Business Term to this product', async () => {
    const links: (typeof link)[] = []
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const directory = directoryResponse(input, [user])
      if (directory) return Promise.resolve(directory)
      const url = new URL(String(input), 'http://localhost')
      if (url.pathname === '/api/data-products/30/available-business-terms')
        return Promise.resolve(Response.json(terms))
      if (url.pathname === '/api/glossaries')
        return Promise.resolve(
          Response.json([
            glossary,
            { ...glossary, id: 99, domain_id: 2, name: 'Other domain glossary' },
          ]),
        )
      if (url.pathname === '/api/data-products/30/business-terms' && init?.method === 'POST') {
        links.push(link)
        return Promise.resolve(Response.json(link, { status: 201 }))
      }
      if (url.pathname === '/api/data-products/30/business-terms')
        return Promise.resolve(Response.json(links))
      return Promise.reject(new Error(`Unexpected request: ${url.pathname}`))
    })
    vi.stubGlobal('fetch', fetchMock)

    const wrapper = mount(DataProductBusinessContext, {
      props: { productId: 30, currentUser: user, users: [user] },
    })
    await flushPromises()

    expect(wrapper.get('#business-context-finder-title').text()).toBe(
      'Find and link business terms',
    )
    expect(wrapper.text()).toContain('All (2)')
    expect(wrapper.text()).toContain('Core glossary (2)')
    // The finder exposes only Glossaries represented by this Product's eligible terms.
    expect(wrapper.text()).not.toContain('Other domain glossary')
    expect(wrapper.findAll('.business-context__result')).toHaveLength(2)

    await wrapper.get('input[type="search"]').setValue('Customer ID')
    expect(wrapper.findAll('.business-context__result')).toHaveLength(1)
    expect(wrapper.get('.business-context__result').text()).toContain('Customer ID')
    await wrapper.get('input[type="search"]').setValue('')

    await wrapper.get('button.business-context__link-button').trigger('click')
    await flushPromises()

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/data-products/30/business-terms',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ business_term_id: terms[0].id }),
      }),
    )
    expect(wrapper.text()).toContain('Linked business terms (1)')
    expect(wrapper.text()).toContain(
      'Link proposed — publish the Business Term’s working revision to activate it.',
    )
    expect(wrapper.findAll('.business-context__result')).toHaveLength(1)
    wrapper.unmount()
  })

  it('proposes unlinking a published Business Term using its row version', async () => {
    let savedLink = { ...link, state: 'published' as const, row_version: 4 }
    const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const directory = directoryResponse(input, [user])
      if (directory) return Promise.resolve(directory)
      const url = new URL(String(input), 'http://localhost')
      if (url.pathname === '/api/data-products/30/available-business-terms')
        return Promise.resolve(Response.json(terms))
      if (url.pathname === '/api/glossaries') return Promise.resolve(Response.json([glossary]))
      if (url.pathname === '/api/data-products/30/business-terms/11' && init?.method === 'DELETE') {
        savedLink = { ...savedLink, pending_retirement: true, row_version: 5 }
        return Promise.resolve(new Response(null, { status: 204 }))
      }
      if (url.pathname === '/api/data-products/30/business-terms')
        return Promise.resolve(Response.json([savedLink]))
      return Promise.reject(new Error(`Unexpected request: ${url.pathname}`))
    })
    vi.stubGlobal('fetch', fetchMock)

    const wrapper = mount(DataProductBusinessContext, {
      props: { productId: 30, currentUser: user, users: [user] },
    })
    await flushPromises()

    await wrapper.get('[aria-label="Unlink Customer"]').trigger('click')
    await flushPromises()

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/data-products/30/business-terms/11',
      expect.objectContaining({
        method: 'DELETE',
        headers: expect.objectContaining({ 'If-Match': '"4"' }),
      }),
    )
    expect(wrapper.text()).toContain(
      'Unlink proposed — publish the Business Term’s working revision to remove it.',
    )
    expect(wrapper.find('[aria-label="Cancel unlink proposal for Customer"]').exists()).toBe(true)
    wrapper.unmount()
  })

  it('shows an unavailable state instead of a zero-link state when relationship loading fails', async () => {
    let relationshipRequestFails = true
    const fetchMock = vi.fn((input: RequestInfo | URL) => {
      const directory = directoryResponse(input, [user])
      if (directory) return Promise.resolve(directory)
      const url = new URL(String(input), 'http://localhost')
      if (url.pathname === '/api/data-products/30/available-business-terms')
        return Promise.resolve(Response.json(terms))
      if (url.pathname === '/api/glossaries') return Promise.resolve(Response.json([glossary]))
      if (url.pathname === '/api/data-products/30/business-terms') {
        return Promise.resolve(
          relationshipRequestFails
            ? Response.json({ detail: 'Relationship service unavailable' }, { status: 500 })
            : Response.json([]),
        )
      }
      return Promise.reject(new Error(`Unexpected request: ${url.pathname}`))
    })
    vi.stubGlobal('fetch', fetchMock)

    const wrapper = mount(DataProductBusinessContext, {
      props: { productId: 30, currentUser: user, users: [user] },
    })
    await flushPromises()

    expect(wrapper.get('#business-context-linked-title').text()).toContain('—')
    expect(wrapper.get('.business-context__linked [role="alert"]').text()).toContain('unavailable')
    expect(wrapper.get('.business-context__glossary-chip').text()).toContain('All (—)')
    expect(wrapper.text()).not.toContain('No business terms are linked')

    relationshipRequestFails = false
    await wrapper.get('.business-context__error button').trigger('click')
    await flushPromises()

    expect(wrapper.get('#business-context-linked-title').text()).toContain('(0)')
    expect(wrapper.text()).toContain('No business terms are linked to this data product yet.')
    wrapper.unmount()
  })
})
