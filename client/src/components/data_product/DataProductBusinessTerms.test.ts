import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import DataProductBusinessTerms from './DataProductBusinessTerms.vue'

const user = {
  id: 2,
  username: 'term-owner',
  firstname: 'Term',
  lastname: 'Owner',
  email: 'term-owner@example.com',
  is_disabled: false,
  roles_and_responsibilities: [],
  role: 'guest' as const,
}
const term = {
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
}
const link = {
  id: 21,
  data_product_id: 30,
  business_term_id: term.id,
  business_term_name: term.name,
  business_term_definition: term.definition,
  glossary_id: term.glossary_id,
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

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('DataProductBusinessTerms', () => {
  it('proposes a link and explains that publication is required', async () => {
    let links: (typeof link)[] = []
    const fetch = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), 'http://localhost')
      if (url.pathname === '/api/data-products/30/available-business-terms') {
        return Promise.resolve(Response.json([term]))
      }
      if (url.pathname === '/api/data-products/30/business-terms' && init?.method === 'POST') {
        links = [link]
        return Promise.resolve(Response.json(link, { status: 201 }))
      }
      if (url.pathname === '/api/data-products/30/business-terms') {
        return Promise.resolve(Response.json(links))
      }
      return Promise.reject(new Error(`Unexpected request: ${url.pathname}`))
    })
    vi.stubGlobal('fetch', fetch)

    const wrapper = mount(DataProductBusinessTerms, {
      props: { productId: 30, currentUser: user },
    })
    await flushPromises()
    expect(
      wrapper
        .get('#business-term-choice')
        .findAll('option')
        .map((option) => option.text()),
    ).toContain('Customer')

    await wrapper.get('#business-term-choice').setValue(String(term.id))
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(fetch).toHaveBeenCalledWith(
      '/api/data-products/30/business-terms',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ business_term_id: term.id }),
      }),
    )
    expect(wrapper.text()).toContain('Proposed — publish the Business Term’s working revision')
    expect(wrapper.get('a[href="#business-terms/11"]').text()).toBe('Customer')
  })
})
