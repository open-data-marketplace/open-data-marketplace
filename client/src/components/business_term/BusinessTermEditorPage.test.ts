import { directoryResponse } from '../../testUtils'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import BusinessTermEditorPage from './BusinessTermEditorPage.vue'
import { chooseSelectOption } from '../../testUtils'
import { accountTerm, ownsType, relationship } from '../relationship/testData'
import type { BusinessTerm } from '../../services/businessTerms'
import { getEffectiveCapabilities } from '../../services/authorization'

const alice = {
  id: 1,
  username: 'alice',
  firstname: 'Alice',
  lastname: 'Example',
  email: 'alice@example.com',
  is_disabled: false,
  roles_and_responsibilities: [],
  role: 'guest' as const,
}
const administrator = { ...alice, role: 'admin' as const }
const bob = {
  ...alice,
  id: 2,
  username: 'bob',
  firstname: 'Bob',
  lastname: 'Example',
  email: 'bob@example.com',
}
const glossary = {
  id: 20,
  name: 'Customer glossary',
  description: 'Customer vocabulary',
  domain_id: 10,
  glossary_owner_id: 1,
  allow_incoming_cross_glossary_relationships: true,
  allow_outgoing_cross_glossary_relationships: true,
}
const secondGlossary = { ...glossary, id: 21, name: 'Finance glossary' }
const term = {
  id: 30,
  glossary_id: 20,
  parent_id: null,
  parent: null,
  current: true,
  version: 4,
  archived: false,
  name: 'Customer',
  definition: 'A person or organization that receives a service.',
  status: 'published' as const,
  business_term_owner_id: 1,
  published_revision_id: 80,
  working_revision_id: null,
  row_version: 3,
  created_at: '2024-10-02T10:24:00',
  updated_at: '2024-10-03T11:45:00',
}

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

async function setRemoteSearch(id: string, value: string) {
  const input = document.getElementById(id) as HTMLInputElement | null
  if (!input) throw new Error(`Unable to find ${id}`)
  input.value = value
  input.dispatchEvent(new Event('input', { bubbles: true }))
  await flushPromises()
}

async function chooseOpenOption(id: string, label: string) {
  const options = document.querySelectorAll(`#${id}-listbox [role="option"]`)
  const option = [...options].find((candidate) =>
    candidate.querySelector('.app-select__option-label')?.textContent?.includes(label),
  )
  if (!option) throw new Error(`Unable to find option ${label}`)
  option.dispatchEvent(new MouseEvent('click', { bubbles: true }))
  await flushPromises()
}

// Model asynchronous API responses while exercising business term editing.
function editorApi(
  fetchMock: ReturnType<typeof vi.fn<(path: string, options?: RequestInit) => Promise<Response>>>,
  record: BusinessTerm = term,
) {
  let current = record
  let relationships: ReturnType<typeof relationship>[] = []
  fetchMock.mockImplementation((path: string, options?: RequestInit) => {
    if (path === '/api/business-terms/30') return Promise.resolve(jsonResponse(current))
    if (path.startsWith('/api/business-terms/30/relationships')) {
      if (options?.method === 'POST') {
        const draft = relationship({ state: 'draft', introduced_revision_id: null })
        relationships = [...relationships, draft]
        current = { ...current, working_revision_id: 90, row_version: 4 }
        return Promise.resolve(jsonResponse(draft))
      }
      return Promise.resolve(jsonResponse(relationships))
    }
    if (path.startsWith('/api/glossaries/20/relationship-types'))
      return Promise.resolve(jsonResponse([ownsType]))
    if (path.startsWith('/api/glossaries/relationship-targets?'))
      return Promise.resolve(
        jsonResponse([{ ...secondGlossary, business_term_count: 1, is_current_glossary: false }]),
      )
    if (path.startsWith('/api/business-terms/relationship-targets?')) {
      const targetGlossaryIds = new URLSearchParams(path.split('?')[1]).getAll('target_glossary_id')
      return Promise.resolve(jsonResponse(targetGlossaryIds.includes('21') ? [accountTerm] : []))
    }
    if (path.startsWith('/api/business-terms?')) {
      return Promise.resolve(
        jsonResponse([
          {
            id: 32,
            glossary_id: 20,
            name: 'Individual customer',
            definition_preview: 'A customer who acts as an individual.',
          },
        ]),
      )
    }
    if (path === '/api/business-terms/30/working' && options?.method === 'PUT') {
      const parentId = JSON.parse(String(options.body)).parent_id as number | null
      return Promise.resolve(
        jsonResponse({
          ...term,
          parent_id: parentId,
          parent: parentId === 32 ? { id: 32, glossary_id: 20, name: 'Individual customer' } : null,
          working_revision_id: 90,
          row_version: 4,
        }),
      )
    }
    if (path === '/api/business-terms/30/working/publish') {
      return Promise.resolve(jsonResponse({ ...term, version: 5, row_version: 5 }))
    }
    if (path === '/api/business-terms/30/working') {
      return Promise.resolve(
        new Response(JSON.stringify({ detail: 'There is no working draft' }), { status: 404 }),
      )
    }
    if (path === '/api/business-terms/30/published') {
      return Promise.resolve(
        jsonResponse({
          id: 80,
          kind: record.kind ?? 'business_term',
          name: record.name,
          definition: record.definition,
          properties: [{ name: 'Steward', value: 'Ann' }],
        }),
      )
    }
    if (path.startsWith('/api/glossaries?'))
      return Promise.resolve(jsonResponse([glossary, secondGlossary]))
    const directory = directoryResponse(path, [alice, bob])
    if (directory) return Promise.resolve(directory)
    throw new Error(`Unexpected request: ${path}`)
  })
}

afterEach(() => vi.unstubAllGlobals())

describe('BusinessTermEditorPage edit mode', () => {
  it.each(['business_object', 'business_attribute'] as const)(
    'uses green styling and saves only the local definition for a referenced %s',
    async (kind) => {
      vi.mocked(getEffectiveCapabilities).mockImplementation(async (resource_type) => ({
        resource_type,
        edit: resource_type === kind,
        publish: false,
        manage_ownership: false,
      }))
      const fetchMock = vi.fn<(path: string, options?: RequestInit) => Promise<Response>>()
      const reference = {
        ...term,
        kind,
        is_imported: true,
        referenced_business_concept_id: 99,
        working_revision_id: 90,
        definition: 'Collection-specific wording',
      }
      editorApi(fetchMock, reference)
      const original = fetchMock.getMockImplementation()!
      fetchMock.mockImplementation((path, options) => {
        if (path === '/api/business-terms/30/reference') {
          expect(options?.method).toBe('PATCH')
          expect(options?.headers).toMatchObject({ 'If-Match': '"3"' })
          expect(JSON.parse(String(options?.body))).toEqual({
            definition: 'Updated local definition',
          })
          return Promise.resolve(
            jsonResponse({ ...reference, definition: 'Updated local definition', row_version: 4 }),
          )
        }
        return original(path, options)
      })
      vi.stubGlobal('fetch', fetchMock)
      const wrapper = mount(BusinessTermEditorPage, {
        props: { termId: 30, currentUser: administrator },
      })
      await flushPromises()
      expect(wrapper.get('h1').text()).toBe('Edit virtual reference')
      expect(wrapper.get('.entity-hero').attributes('data-hero-family')).toBe('business-layer')
      expect((wrapper.get('#business-term-definition').element as HTMLTextAreaElement).value).toBe(
        reference.definition,
      )
      expect(wrapper.get('#business-term-definition').attributes('disabled')).toBeUndefined()
      for (const id of ['kind', 'glossary', 'name', 'parent', 'status', 'owner', 'change-reason']) {
        expect(wrapper.get(`#business-term-${id}`).attributes('disabled'), id).toBeDefined()
      }
      for (const field of wrapper.findAll(
        '.business-term-properties input, .business-term-properties button',
      )) {
        expect(field.attributes('disabled')).toBeDefined()
      }
      expect(wrapper.find('.business-term-save-draft').exists()).toBe(false)
      expect(fetchMock.mock.calls.some(([path]) => path === '/api/business-terms/30/working')).toBe(
        false,
      )
      await wrapper.get('#business-term-definition').setValue('Updated local definition')
      await wrapper.get('form.business-term-form').trigger('submit')
      await flushPromises()
      expect(wrapper.emitted('saved')).toEqual([[]])
      expect(
        fetchMock.mock.calls.some(([path]) => path === '/api/business-terms/30/working/publish'),
      ).toBe(false)
      wrapper.unmount()
    },
  )

  it.each(['business_object', 'business_attribute'] as const)(
    'uses green styling for a native %s without disabling its normal fields',
    async (kind) => {
      const fetchMock = vi.fn<(path: string, options?: RequestInit) => Promise<Response>>()
      editorApi(fetchMock, { ...term, kind })
      vi.stubGlobal('fetch', fetchMock)
      const wrapper = mount(BusinessTermEditorPage, {
        props: { termId: 30, currentUser: administrator },
      })
      await flushPromises()
      expect(wrapper.get('.entity-hero').attributes('data-hero-family')).toBe('business-layer')
      expect(wrapper.get('#business-term-name').attributes('disabled')).toBeUndefined()
      expect(wrapper.get('#business-term-kind').attributes('disabled')).toBeUndefined()
      wrapper.unmount()
    },
  )

  it('retains the unsaved reference definition when optimistic locking rejects saving', async () => {
    const fetchMock = vi.fn<(path: string, options?: RequestInit) => Promise<Response>>()
    editorApi(fetchMock, { ...term, kind: 'business_attribute', is_imported: true })
    const original = fetchMock.getMockImplementation()!
    fetchMock.mockImplementation((path, options) =>
      path === '/api/business-terms/30/reference'
        ? Promise.resolve(
            new Response(JSON.stringify({ detail: 'Changed by another editor' }), { status: 412 }),
          )
        : original(path, options),
    )
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(BusinessTermEditorPage, {
      props: { termId: 30, currentUser: administrator },
    })
    await flushPromises()
    await wrapper.get('#business-term-definition').setValue('Unsaved reference definition')
    await wrapper.get('form.business-term-form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('changed by someone else')
    expect((wrapper.get('#business-term-definition').element as HTMLTextAreaElement).value).toBe(
      'Unsaved reference definition',
    )
    expect(wrapper.emitted('saved')).toBeUndefined()
    wrapper.unmount()
  })

  it('keeps the Business layer creation hero above the editor container with integrated breadcrumbs', async () => {
    // Starting an Object uses the catalogue identity while the same form still supports Attributes.
    const fetchMock = vi.fn<(path: string, options?: RequestInit) => Promise<Response>>()
    editorApi(fetchMock)
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(BusinessTermEditorPage, {
      props: { currentUser: administrator, businessLayer: true },
    })
    await flushPromises()
    const banner = wrapper.get('.marketplace-page-frame > .entity-hero--bleed')
    expect(banner.classes()).toContain('entity-hero--bleed')
    expect(banner.attributes('data-hero-family')).toBe('business-layer')
    expect(banner.get('.app-breadcrumb').attributes('data-breadcrumb-placement')).toBe('integrated')
    expect(banner.get('.entity-hero-icon').attributes('data-entity-icon')).toBe('shapes')
    expect(banner.get('h1').text()).toBe('Create business object')
    expect(wrapper.findAll('h1')).toHaveLength(1)
    expect(wrapper.find('.glossary-editor-container .entity-hero').exists()).toBe(false)
    await chooseSelectOption(wrapper, 'business-term-kind', 'Business Attribute')
    expect(banner.get('h1').text()).toBe('Create business attribute')
    expect(banner.get('.entity-hero-icon').attributes('data-entity-icon')).toBe('shapes')
    wrapper.unmount()
  })
  it.each(['published', 'draft'] as const)(
    'shows the current %s status and saves only a draft without publishing permission',
    async (status) => {
      vi.mocked(getEffectiveCapabilities).mockResolvedValue({
        resource_type: 'business_term',
        edit: true,
        publish: false,
      })
      const fetchMock = vi.fn<(path: string, options?: RequestInit) => Promise<Response>>()
      editorApi(fetchMock, { ...term, status })
      vi.stubGlobal('fetch', fetchMock)
      const wrapper = mount(BusinessTermEditorPage, {
        props: { termId: 30, currentUser: alice },
        attachTo: document.body,
      })
      await flushPromises()

      expect(wrapper.get('#business-term-status .app-select__value').text()).toBe(
        status === 'published' ? 'Published' : 'Draft',
      )
      await wrapper.get('#business-term-status').trigger('click')
      const options = document.querySelectorAll('#business-term-status-listbox [role="option"]')
      expect(Array.from(options, (option) => option.textContent?.trim())).toEqual([
        'Draft',
        'Published',
      ])
      expect(options[0].hasAttribute('disabled')).toBe(false)
      expect(options[1].hasAttribute('disabled')).toBe(true)
      await wrapper.get('#business-term-status').trigger('keydown', { key: 'Escape' })
      await wrapper.get('#business-term-definition').setValue('Draft wording')
      await wrapper.get('form.business-term-form').trigger('submit')
      await flushPromises()

      expect(
        fetchMock.mock.calls.some(
          ([path, options]) =>
            path === '/api/business-terms/30/working' && options?.method === 'PUT',
        ),
      ).toBe(true)
      expect(
        fetchMock.mock.calls.some(([path]) => path === '/api/business-terms/30/working/publish'),
      ).toBe(false)
      expect(wrapper.emitted('saved')).toEqual([[]])

      await chooseSelectOption(wrapper, 'business-term-status', 'Draft')
      expect(wrapper.get('#business-term-status .app-select__value').text()).toBe('Draft')
      wrapper.unmount()
    },
  )

  it('loads the current term, glossary, status and available metadata as read-only information', async () => {
    const fetchMock = vi.fn<(path: string, options?: RequestInit) => Promise<Response>>()
    editorApi(fetchMock)
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(BusinessTermEditorPage, { props: { termId: 30, currentUser: alice } })
    await flushPromises()

    expect(wrapper.get('h1').text()).toBe('Edit business term')
    expect(wrapper.get('.entity-hero').attributes('data-hero-variant')).toBe('neutral')
    expect(wrapper.get('.entity-hero').attributes('data-hero-family')).toBe('business-term')
    expect(wrapper.find('.marketplace-brand-statement').exists()).toBe(false)
    expect(wrapper.get('nav[aria-label="Breadcrumb"]').text()).toContain('Customer glossary')
    expect(wrapper.get('nav[aria-label="Breadcrumb"]').text()).toContain('Customer')
    expect(wrapper.get('#business-term-glossary .app-select__value').text()).toBe(
      'Customer glossary',
    )
    expect(wrapper.get('#business-term-status .app-select__value').text()).toBe('Published')
    expect(wrapper.get('#business-term-owner .app-select__value').text()).toBe('Alice Example')
    expect(wrapper.get('#business-term-owner').attributes('disabled')).toBeDefined()
    expect(fetchMock.mock.calls.some(([path]) => path === '/api/business-terms/30/working')).toBe(
      false,
    )
    expect(wrapper.get('.business-term-information').text()).toContain('02 Oct 2024, 10:24')
    expect(wrapper.get('.business-term-information').text()).toContain('03 Oct 2024, 11:45')
    expect(wrapper.get('.business-term-information').text()).not.toMatch(
      /Created by|Last updated by/,
    )
    expect(
      wrapper
        .get('[aria-label="Business term information and guidance"] .business-term-revision-card')
        .text(),
    ).toContain('Published version')
    expect(
      wrapper
        .get('[aria-label="Business term information and guidance"] .business-term-revision-card')
        .text(),
    ).toContain('4')
    expect(wrapper.get('.business-term-revision-card').text()).toContain('No draft in progress')
    expect(wrapper.get('.business-term-draft-note').text()).toContain('Version 4 stays published')
    expect(wrapper.get('#business-term-glossary').attributes('disabled')).toBeDefined()
    expect((wrapper.get('[aria-label="Property 1 name"]').element as HTMLInputElement).value).toBe(
      'Steward',
    )
    expect(wrapper.text()).not.toMatch(/Archived|Created by|Last updated by/)
    expect(wrapper.get('textarea').attributes('maxlength')).toBeUndefined()
  })

  it('loads, changes and clears the parent with scoped edit searches and explicit null saves', async () => {
    const existingParent = {
      id: 31,
      glossary_id: 20,
      name: 'Customer group',
    }
    const record = { ...term, parent_id: existingParent.id, parent: existingParent }
    const fetchMock = vi.fn<(path: string, options?: RequestInit) => Promise<Response>>()
    editorApi(fetchMock, record)
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(BusinessTermEditorPage, {
      props: { termId: 30, currentUser: alice },
      attachTo: document.body,
    })
    await flushPromises()

    expect(wrapper.get('#business-term-parent .app-select__value').text()).toBe('Customer group')
    await wrapper.get('#business-term-parent').trigger('click')
    await flushPromises()
    await setRemoteSearch('business-term-parent-search', 'Individual')
    await new Promise((resolve) => setTimeout(resolve, 220))
    await flushPromises()
    await chooseOpenOption('business-term-parent', 'Individual customer')

    const searchPath = fetchMock.mock.calls.find(([path]) =>
      path.startsWith('/api/business-terms?'),
    )?.[0]
    const searchParams = new URLSearchParams(searchPath?.split('?')[1])
    expect(searchParams.get('glossary_id')).toBe('20')
    expect(searchParams.get('exclude_id')).toBe('30')
    expect(searchParams.get('compact')).toBe('true')

    await wrapper.get('.business-term-save-draft').trigger('click')
    await flushPromises()
    let saveOptions = fetchMock.mock.calls.find(
      ([path, options]) => path === '/api/business-terms/30/working' && options?.method === 'PUT',
    )?.[1]
    expect(JSON.parse(String(saveOptions?.body)).parent_id).toBe(32)

    await wrapper.get('#business-term-parent-clear').trigger('click')
    await wrapper.get('.business-term-save-draft').trigger('click')
    await flushPromises()
    saveOptions = fetchMock.mock.calls.filter(
      ([path, options]) => path === '/api/business-terms/30/working' && options?.method === 'PUT',
    )[1]?.[1]
    expect(JSON.parse(String(saveOptions?.body)).parent_id).toBeNull()
    wrapper.unmount()
  })

  it.each([true, false])(
    'saves a working revision and publishes it when a draft already exists: %s',
    async (hasDraft) => {
      vi.mocked(getEffectiveCapabilities).mockResolvedValue({
        resource_type: 'business_term',
        edit: true,
        publish: hasDraft,
        archive: true,
        manage_ownership: true,
      })
      const fetchMock = vi.fn<(path: string, options?: RequestInit) => Promise<Response>>()
      editorApi(fetchMock)
      vi.stubGlobal('fetch', fetchMock)
      const wrapper = mount(BusinessTermEditorPage, {
        props: { termId: 30, currentUser: administrator },
      })
      await flushPromises()
      expect(wrapper.get('#business-term-owner').attributes('disabled')).toBeUndefined()
      await chooseSelectOption(wrapper, 'business-term-owner', 'Bob Example')

      await wrapper.get('#business-term-name').setValue('Customer account')
      await wrapper
        .get('#business-term-definition')
        .setValue('A person or organization with a finance account.')
      await wrapper.get('[aria-label="Property 1 value"]').setValue('Bob')
      await wrapper.get('#business-term-change-reason').setValue('Clarified')
      await wrapper.get('form').trigger('submit')
      await flushPromises()

      const calls = fetchMock.mock.calls as [string, RequestInit][]
      const [savePath, saveOptions] = calls[calls.length - 2]
      expect(savePath).toBe('/api/business-terms/30/working')
      expect(saveOptions.method).toBe('PUT')
      expect(saveOptions.headers).toMatchObject({ 'If-Match': '"3"' })
      expect(JSON.parse(saveOptions.body as string)).toEqual({
        kind: 'business_term',
        name: 'Customer account',
        definition: 'A person or organization with a finance account.',
        properties: [{ name: 'Steward', value: 'Bob' }],
        change_reason: 'Clarified',
        business_term_owner_id: bob.id,
        parent_id: null,
      })
      const [publishPath, publishOptions] = calls[calls.length - 1]
      expect(publishPath).toBe('/api/business-terms/30/working/publish')
      expect(publishOptions.headers).toMatchObject({ 'If-Match': '"4"' })
      expect(JSON.parse(publishOptions.body as string)).toEqual({ revision_id: 90 })
      expect(wrapper.emitted('saved')).toEqual([[]])
    },
  )

  it('does not fall back to published content when the working revision fails to load', async () => {
    const fetchMock = vi.fn<(path: string, options?: RequestInit) => Promise<Response>>()
    editorApi(fetchMock, { ...term, working_revision_id: 90 })
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(BusinessTermEditorPage, { props: { termId: 30, currentUser: alice } })
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('revision could not be loaded')
    expect(wrapper.find('form').exists()).toBe(false)
    expect(fetchMock.mock.calls.some(([path]) => path === '/api/business-terms/30/published')).toBe(
      false,
    )
  })

  it('adds a draft relationship to a newly published term without losing edits and saves with the refreshed version', async () => {
    const fetchMock = vi.fn<(path: string, options?: RequestInit) => Promise<Response>>()
    editorApi(fetchMock, { ...term, version: 1 })
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(BusinessTermEditorPage, {
      props: { termId: 30, currentUser: alice },
      attachTo: document.body,
    })
    await flushPromises()

    await wrapper.get('#business-term-definition').setValue('Unsaved definition')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Add relationship')!
      .trigger('click')
    await flushPromises()
    await chooseSelectOption(wrapper, 'relationship-type', 'owns')
    await wrapper.get('#relationship-target-glossary-add').trigger('click')
    await flushPromises()
    await wrapper
      .findAll('#relationship-target-glossary-options [role="option"]')
      .find((option) => option.text().includes('Finance glossary'))!
      .trigger('click')
    await new Promise((resolve) => setTimeout(resolve, 300))
    await flushPromises()
    await wrapper.get('input[type="radio"]').setValue(true)
    await wrapper.get('form.relationship-form').trigger('submit')
    await flushPromises()

    expect(
      fetchMock.mock.calls.find(
        ([path, options]) =>
          path === '/api/business-terms/30/relationships' && options?.method === 'POST',
      )?.[1],
    ).toMatchObject({
      body: JSON.stringify({ relationship_type_id: 5, object_term_id: 31, is_critical: false }),
    })
    expect(wrapper.text()).toContain('Relationship saved as a draft.')
    expect(wrapper.text()).toContain('Draft – not yet published')
    expect(wrapper.text()).toContain('Choose the Published status and Save changes')
    expect(wrapper.text()).not.toContain('Publish pending changes')
    expect(wrapper.text()).not.toContain('Discard working draft')
    expect(wrapper.find('dialog').exists()).toBe(false)
    expect((wrapper.get('#business-term-definition').element as HTMLTextAreaElement).value).toBe(
      'Unsaved definition',
    )
    expect(wrapper.get('.business-term-revision-card').text()).toContain('A draft is in progress')

    await wrapper.get('form.business-term-form').trigger('submit')
    await flushPromises()
    const saveOptions = fetchMock.mock.calls.find(
      ([path, options]) => path === '/api/business-terms/30/working' && options?.method === 'PUT',
    )?.[1]
    expect(saveOptions?.headers).toMatchObject({ 'If-Match': '"4"' })
    expect(JSON.parse(String(saveOptions?.body)).definition).toBe('Unsaved definition')
    expect(
      fetchMock.mock.calls.some(([path]) => path === '/api/business-terms/30/working/publish'),
    ).toBe(true)
    expect(wrapper.emitted('saved')).toEqual([[]])
    wrapper.unmount()
  })

  it.each([
    { record: { ...term, status: 'draft' as const, published_revision_id: null }, user: alice },
    { record: { ...term, business_term_owner_id: bob.id }, user: administrator },
  ])(
    'offers relationship creation to the owner of a draft or an admin',
    async ({ record, user }) => {
      const fetchMock = vi.fn<(path: string, options?: RequestInit) => Promise<Response>>()
      editorApi(fetchMock, record)
      vi.stubGlobal('fetch', fetchMock)
      const wrapper = mount(BusinessTermEditorPage, { props: { termId: 30, currentUser: user } })
      await flushPromises()
      expect(wrapper.text()).toContain('Add relationship')
      wrapper.unmount()
    },
  )

  it('does not offer relationship creation for archived terms', async () => {
    const fetchMock = vi.fn<(path: string, options?: RequestInit) => Promise<Response>>()
    editorApi(fetchMock, { ...term, archived: true })
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(BusinessTermEditorPage, { props: { termId: 30, currentUser: alice } })
    await flushPromises()
    expect(wrapper.find('.term-relationships').exists()).toBe(true)
    expect(wrapper.text()).not.toContain('Add relationship')
    wrapper.unmount()
  })

  it('saves as draft without publishing', async () => {
    const fetchMock = vi.fn<(path: string, options?: RequestInit) => Promise<Response>>()
    editorApi(fetchMock)
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(BusinessTermEditorPage, { props: { termId: 30, currentUser: alice } })
    await flushPromises()
    await wrapper.get('#business-term-definition').setValue('Draft wording')
    await wrapper.get('.business-term-save-draft').trigger('click')
    await flushPromises()

    const [path, options] = fetchMock.mock.lastCall as [string, RequestInit]
    expect(path).toBe('/api/business-terms/30/working')
    expect(options.method).toBe('PUT')
    expect(wrapper.emitted('saved')).toEqual([[]])
  })

  it('explains an edit conflict when the term changed elsewhere', async () => {
    const fetchMock = vi.fn<(path: string, options?: RequestInit) => Promise<Response>>()
    editorApi(fetchMock)
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(BusinessTermEditorPage, { props: { termId: 30, currentUser: alice } })
    await flushPromises()
    fetchMock.mockImplementationOnce(() =>
      Promise.resolve(new Response(JSON.stringify({ detail: 'x' }), { status: 412 })),
    )
    await wrapper.get('.business-term-save-draft').trigger('click')
    await flushPromises()

    expect(wrapper.get('.business-term-form-error').text()).toContain('changed by someone else')
    expect(wrapper.emitted('saved')).toBeUndefined()
  })

  it('shows backend hierarchy validation errors beside the form', async () => {
    const fetchMock = vi.fn<(path: string, options?: RequestInit) => Promise<Response>>()
    editorApi(fetchMock)
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(BusinessTermEditorPage, { props: { termId: 30, currentUser: alice } })
    await flushPromises()
    fetchMock.mockImplementationOnce(() =>
      Promise.resolve(
        new Response(
          JSON.stringify({
            detail: 'A business term cannot be placed beneath one of its descendants',
          }),
          { status: 422 },
        ),
      ),
    )

    await wrapper.get('.business-term-save-draft').trigger('click')
    await flushPromises()

    expect(wrapper.get('.business-term-form-error').text()).toContain(
      'A business term cannot be placed beneath one of its descendants',
    )
  })

  it('does not render the edit form for a non-owner', async () => {
    vi.mocked(getEffectiveCapabilities).mockResolvedValue({
      resource_type: 'business_term',
      edit: false,
      publish: false,
      manage_relationships: false,
    })
    const otherOwnerTerm = { ...term, business_term_owner_id: 2 }
    const fetchMock = vi.fn<(path: string, options?: RequestInit) => Promise<Response>>()
    editorApi(fetchMock, otherOwnerTerm)
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(BusinessTermEditorPage, { props: { termId: 30, currentUser: alice } })
    await flushPromises()

    expect(wrapper.get('[role="alert"]').text()).toBe(
      'Only the business term owner or an admin can edit this business term.',
    )
    expect(wrapper.find('.term-relationships').exists()).toBe(false)
    expect(wrapper.find('form').exists()).toBe(false)
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })
})
