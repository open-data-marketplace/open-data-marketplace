import { directoryResponse } from '../../testUtils'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import EditGlossaryPage from './EditGlossaryPage.vue'
import { chooseSelectOption } from '../../testUtils'
import { getEffectiveCapabilities } from '../../services/authorization'
import type { BusinessTerm } from '../../services/businessTerms'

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
  status: 'private' as const,
  glossary_parent_id: null,
  allow_incoming_cross_glossary_relationships: false,
  allow_outgoing_cross_glossary_relationships: false,
}
const domains = [
  { id: 10, name: 'Finance', description: 'Finance data', functional_owner_id: 1 },
  { id: 11, name: 'Risk', description: 'Risk data', functional_owner_id: 2 },
]
const users = [
  currentUser,
  { id: 2, username: 'bob', email: 'bob@example.com', role: 'guest' as const },
]
const businessTerms = [
  {
    id: 30,
    glossary_id: 20,
    name: 'Customer',
    definition: 'A customer.',
    business_term_owner_id: 1,
    kind: 'business_term' as BusinessTerm['kind'],
  },
]

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

function stubGlossaryEditApi(updatedGlossary = glossary, linkedTerms = businessTerms) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input)
    if (path === '/api/glossaries/20' && init?.method === 'PUT')
      return jsonResponse(updatedGlossary)
    if (path === '/api/glossaries/20') return jsonResponse(glossary)
    if (path.startsWith('/api/domains?')) return jsonResponse(domains)
    const directory = directoryResponse(path, users)
    if (directory) return directory
    if (path.startsWith('/api/business-terms?')) return jsonResponse(linkedTerms)
    throw new Error(`Unexpected request: ${path}`)
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

afterEach(() => vi.unstubAllGlobals())

describe('EditGlossaryPage', () => {
  it.each([false, true])(
    'keeps the sidebar in its Collection context: %s',
    async (collectionContext) => {
      // A shared container can hold different entry kinds; its displayed count follows the current task.
      stubGlossaryEditApi(glossary, [
        ...businessTerms,
        { ...businessTerms[0], id: 31, kind: 'business_object' },
        { ...businessTerms[0], id: 32, kind: 'business_attribute' },
      ])
      const wrapper = mount(EditGlossaryPage, {
        props: { glossaryId: 20, currentUser, collectionContext },
      })
      await flushPromises()
      const context = collectionContext ? 'Collection' : 'Glossary'
      expect(wrapper.get('aside').attributes('aria-label')).toBe(`${context} information and links`)
      const information = wrapper.get('.glossary-information-card')
      expect(information.get('h2').text()).toBe(`${context} information`)
      const count = information.get('li:last-child')
      expect(count.text()).toContain(collectionContext ? 'Objects & attributes' : 'Business terms')
      expect(count.get('strong').text()).toBe(collectionContext ? '2' : '1')
      const back = wrapper.get('.glossary-related-links a')
      expect(back.text()).toBe(collectionContext ? 'Back to Collection' : 'Back to glossary')
      expect(back.attributes('href')).toBe(
        collectionContext ? '#business-layer/collections/20' : '#glossary',
      )
      wrapper.unmount()
    },
  )

  it('shows real glossary context and submits the existing update contract', async () => {
    const fetchMock = stubGlossaryEditApi()
    const wrapper = mount(EditGlossaryPage, { props: { glossaryId: 20, currentUser } })
    await flushPromises()

    expect(wrapper.get('h1').text()).toBe('Customer glossary')
    expect(wrapper.get('[aria-label="Breadcrumb"]').text()).toContain('Customer glossary')
    expect((wrapper.get('#glossary-name').element as HTMLInputElement).value).toBe(
      'Customer glossary',
    )
    expect((wrapper.get('#glossary-description').element as HTMLTextAreaElement).value).toBe(
      'Customer vocabulary',
    )
    expect(wrapper.get('#glossary-domain').text()).toContain('Finance')
    expect(wrapper.get('#glossary-owner').text()).toContain('alice')
    expect(wrapper.get('#glossary-owner').attributes('disabled')).toBeDefined()
    expect(wrapper.get('#glossary-status').text()).toContain('Private')
    expect((wrapper.get('#glossary-allow-incoming').element as HTMLInputElement).checked).toBe(
      false,
    )
    expect((wrapper.get('#glossary-allow-outgoing').element as HTMLInputElement).checked).toBe(
      false,
    )
    expect(wrapper.get('.glossary-information-card').text()).toContain('Finance')
    expect(wrapper.get('.glossary-information-card').text()).toContain('alice')
    expect(wrapper.get('.glossary-information-card').text()).toContain('Private')
    expect(wrapper.get('.glossary-information-card').text()).toContain('1')

    await wrapper.get('#glossary-name').setValue('Customer language')
    await chooseSelectOption(wrapper, 'glossary-domain', 'Risk')
    await chooseSelectOption(wrapper, 'glossary-status', 'Public')
    await wrapper.get('#glossary-allow-incoming').setValue(true)
    await wrapper.get('#glossary-allow-outgoing').setValue(true)
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/glossaries/20',
      expect.objectContaining({
        method: 'PUT',
        body: JSON.stringify({
          name: 'Customer language',
          description: 'Customer vocabulary',
          domain_id: 11,
          glossary_owner_id: 1,
          glossary_parent_id: null,
          status: 'public',
          allow_incoming_cross_glossary_relationships: true,
          allow_outgoing_cross_glossary_relationships: true,
        }),
      }),
    )
    expect(wrapper.emitted('saved')).toBeTruthy()
  })

  it('blocks edits by users who are neither the owner nor an admin', async () => {
    vi.mocked(getEffectiveCapabilities).mockImplementation(async (resourceType, context) => ({
      resource_type: resourceType,
      edit: context?.resourceId !== 20,
      create: true,
    }))
    stubGlossaryEditApi()
    const wrapper = mount(EditGlossaryPage, {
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

    expect(wrapper.get('[role="alert"]').text()).toBe(
      'Only the glossary owner or an admin can edit this glossary.',
    )
    expect(wrapper.find('form').exists()).toBe(false)
  })
})
