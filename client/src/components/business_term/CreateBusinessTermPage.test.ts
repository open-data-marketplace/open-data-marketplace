import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import CreateBusinessTermPage from './CreateBusinessTermPage.vue'
import BusinessTermForm from './BusinessTermForm.vue'
import { chooseSelectOption } from '../../testUtils'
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
const glossaries = [
  {
    id: 20,
    name: 'Customer glossary',
    description: 'Customer vocabulary',
    domain_id: 10,
    glossary_owner_id: 1,
    allow_incoming_cross_glossary_relationships: false,
    allow_outgoing_cross_glossary_relationships: false,
  },
]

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

afterEach(() => vi.unstubAllGlobals())

describe('CreateBusinessTermPage', () => {
  it('starts empty with the real owner, guidance, status, and no unsupported metadata', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(glossaries)))
    const wrapper = mount(CreateBusinessTermPage, { props: { currentUser, initialGlossaryId: 20 } })
    await flushPromises()

    expect((wrapper.get('#business-term-name').element as HTMLInputElement).value).toBe('')
    expect((wrapper.get('#business-term-definition').element as HTMLTextAreaElement).value).toBe('')
    expect(wrapper.get('#business-term-owner .app-select__value').text()).toBe('Alice Example')
    expect(wrapper.get('#business-term-owner').attributes('disabled')).toBeDefined()
    expect(wrapper.get('#business-term-status .app-select__value').text()).toBe('Draft')
    expect(wrapper.text()).toContain('About this business term')
    expect(wrapper.text()).not.toMatch(/Created|Last updated|Tags|Steward|Term type/)
    expect(wrapper.get('#business-term-definition').attributes('maxlength')).toBeUndefined()
    expect(wrapper.find('.term-relationships').exists()).toBe(false)
    await wrapper.get('.business-term-actions > .secondary-button').trigger('click')
    expect(wrapper.emitted('cancel')).toEqual([[]])
  })

  it('keeps the parent selector disabled until a glossary is selected', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(glossaries)))
    const wrapper = mount(CreateBusinessTermPage, {
      props: { currentUser, initialGlossaryId: null },
    })
    await flushPromises()

    expect(wrapper.get('#business-term-parent').attributes('disabled')).toBeDefined()
    expect(wrapper.text()).toContain('Select a glossary before choosing a parent business term.')
  })

  it('shows parent-search loading, empty and error states', async () => {
    let finishSearch: ((response: Response) => void) | undefined
    const fetchMock = vi.fn<(path: string) => Promise<Response>>((path) => {
      if (path.startsWith('/api/glossaries?')) return Promise.resolve(jsonResponse(glossaries))
      return new Promise((resolve) => {
        finishSearch = resolve
      })
    })
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(CreateBusinessTermPage, {
      props: { currentUser, initialGlossaryId: 20 },
      attachTo: document.body,
    })
    await flushPromises()

    await wrapper.get('#business-term-parent').trigger('click')
    await flushPromises()
    expect(
      document.querySelector('#business-term-parent-listbox [role="status"]')?.textContent,
    ).toBe('Searching…')
    finishSearch?.(jsonResponse([]))
    await flushPromises()
    expect(
      document.querySelector('#business-term-parent-listbox [role="status"]')?.textContent,
    ).toBe('No options found')

    wrapper.unmount()
  })

  it('shows a retryable error when parent search fails', async () => {
    const fetchMock = vi.fn<(path: string) => Promise<Response>>((path) =>
      path.startsWith('/api/glossaries?')
        ? Promise.resolve(jsonResponse(glossaries))
        : Promise.resolve(
            new Response(JSON.stringify({ detail: 'Parent search is unavailable.' }), {
              status: 503,
            }),
          ),
    )
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(CreateBusinessTermPage, {
      props: { currentUser, initialGlossaryId: 20 },
      attachTo: document.body,
    })
    await flushPromises()

    await wrapper.get('#business-term-parent').trigger('click')
    await flushPromises()

    expect(document.querySelector('.retry-notice')?.textContent).toContain(
      'Options could not be loaded',
    )
    wrapper.unmount()
  })

  it('preserves validation and prevents double submission while saving', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(glossaries))
      .mockImplementationOnce(() => new Promise(() => {}))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(CreateBusinessTermPage, { props: { currentUser, initialGlossaryId: 20 } })
    await flushPromises()
    await wrapper.get('#business-term-name').setValue('   ')
    await wrapper.get('#business-term-definition').setValue('Definition')
    await wrapper.get('form').trigger('submit')
    expect(fetchMock).toHaveBeenCalledTimes(1)
    await wrapper.get('#business-term-name').setValue('Customer')
    await wrapper.get('form').trigger('submit')
    await wrapper.get('form').trigger('submit')
    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(wrapper.get('.business-term-actions__right .save-button').text()).toBe('Creating...')
    expect(
      wrapper.get('.business-term-actions__right .save-button').attributes('disabled'),
    ).toBeDefined()
    expect(
      wrapper.get('.business-term-actions > .secondary-button').attributes('disabled'),
    ).toBeDefined()
    expect(wrapper.get('#business-term-glossary').attributes('disabled')).toBeDefined()
  })

  it('shows required field errors below the affected inputs', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(glossaries)))
    const wrapper = mount(CreateBusinessTermPage, { props: { currentUser, initialGlossaryId: 20 } })
    await flushPromises()

    await wrapper.get('form').trigger('submit')

    expect(wrapper.get('#business-term-name').attributes('aria-invalid')).toBe('true')
    expect(wrapper.get('#business-term-name-error').text()).toBe(
      'A business term name is required.',
    )
    expect(wrapper.get('#business-term-definition').attributes('aria-invalid')).toBe('true')
    expect(wrapper.get('#business-term-definition-error').text()).toBe('A definition is required.')
  })

  it('uses the changed glossary assignment and preserves save errors and entered values', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        jsonResponse([...glossaries, { ...glossaries[0], id: 21, name: 'Finance glossary' }]),
      )
      .mockRejectedValueOnce(new Error('Unable to create business term.'))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(CreateBusinessTermPage, { props: { currentUser, initialGlossaryId: 20 } })
    await flushPromises()
    await chooseSelectOption(wrapper, 'business-term-glossary', 'Finance glossary')
    await wrapper.get('#business-term-name').setValue('Customer')
    await wrapper.get('#business-term-definition').setValue('Definition')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    const [, options] = fetchMock.mock.lastCall as [string, RequestInit]
    expect(JSON.parse(options.body as string).glossary_id).toBe(21)
    expect(wrapper.get('[role="alert"]').text()).toBe('Unable to create business term.')
    expect((wrapper.get('#business-term-name').element as HTMLInputElement).value).toBe('Customer')
    expect(
      wrapper.get('.business-term-actions__right .save-button').attributes('disabled'),
    ).toBeUndefined()
    expect(wrapper.emitted('created')).toBeUndefined()
  })

  it.each(['empty', 'error'])('keeps the glossary %s state accessible', async (state) => {
    const fetchMock =
      state === 'empty'
        ? vi.fn().mockResolvedValue(jsonResponse([]))
        : vi.fn().mockRejectedValue(new Error('Unable to load glossaries.'))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(CreateBusinessTermPage, { props: { currentUser, initialGlossaryId: 20 } })
    expect(wrapper.get('[role="status"]').text()).toBe('Loading glossaries...')
    await flushPromises()
    expect(wrapper.get('#business-term-glossary').attributes('disabled')).toBeDefined()
    expect(wrapper.text()).toContain(
      state === 'empty'
        ? 'Create a glossary before adding business terms.'
        : 'Unable to load glossaries.',
    )
  })

  it('supports populated edit presentation in the same form without a separate layout', () => {
    const wrapper = mount(BusinessTermForm, {
      props: {
        mode: 'edit',
        glossaryId: 20,
        parentId: null,
        name: 'Customer',
        definition: 'A customer definition.',
        status: 'draft',
        ownerId: 1,
        glossaries,
        loading: false,
        saving: false,
        users: [currentUser],
        currentUser,
        canEditOwner: false,
        canSubmit: true,
        glossaryError: '',
        ownerError: '',
        error: '',
        term: {
          id: 30,
          glossary_id: 20,
          parent_id: null,
          parent: null,
          name: 'Customer',
          definition: 'A customer definition.',
          status: 'draft',
          business_term_owner_id: 1,
          current: true,
          version: 1,
          archived: false,
          published_revision_id: null,
          working_revision_id: 80,
          row_version: 1,
          created_at: '2024-10-02T10:24:00',
          updated_at: '2024-10-02T10:24:00',
        },
      },
    })
    expect(wrapper.get('#business-term-details-title').text()).toBe('Business term details')
    // Editing a glossary term keeps its kind fixed, just like creation.
    expect(wrapper.find('#business-term-kind').exists()).toBe(false)
    expect(wrapper.get('#business-term-glossary').text()).toContain('Customer glossary')
    expect((wrapper.get('#business-term-name').element as HTMLInputElement).value).toBe('Customer')
    expect((wrapper.get('#business-term-definition').element as HTMLTextAreaElement).value).toBe(
      'A customer definition.',
    )
    expect(wrapper.find('#business-term-change-reason').exists()).toBe(true)
    expect(wrapper.find('#business-term-archived').exists()).toBe(false)
  })

  it.each(['draft', 'published'] as const)(
    'creates a %s term in the selected glossary for the current user',
    async (status) => {
      const fetchMock = vi
        .fn()
        .mockResolvedValueOnce(jsonResponse(glossaries))
        .mockResolvedValueOnce(
          jsonResponse({
            id: 30,
            glossary_id: 20,
            current: true,
            version: 1,
            archived: false,
            name: 'Customer ID',
            definition: 'A unique identifier for a customer.',
            status: 'draft',
            business_term_owner_id: 1,
          }),
        )
      vi.stubGlobal('fetch', fetchMock)
      const wrapper = mount(CreateBusinessTermPage, {
        props: { currentUser, initialGlossaryId: 20 },
      })
      await flushPromises()

      expect(wrapper.get('h1').text()).toBe('Create business term')
      // Authors supply the meaning while the glossary workflow supplies Business Term as its kind.
      expect(wrapper.find('#business-term-kind').exists()).toBe(false)
      expect(wrapper.get('#business-term-glossary').text()).toContain('Customer glossary')
      await wrapper.get('#business-term-name').setValue('Customer ID')
      await wrapper.get('#business-term-definition').setValue('A unique identifier for a customer.')
      // The creation request carries the author's publication choice to the existing API workflow.
      if (status === 'published')
        await chooseSelectOption(wrapper, 'business-term-status', 'Published')
      await wrapper.get('form').trigger('submit')
      await flushPromises()

      expect(fetchMock).toHaveBeenLastCalledWith(
        '/api/business-terms',
        expect.objectContaining({ method: 'POST' }),
      )
      const [, requestOptions] = fetchMock.mock.lastCall as [string, RequestInit]
      expect(JSON.parse(requestOptions.body as string)).toEqual({
        kind: 'business_term',
        glossary_id: 20,
        parent_id: null,
        name: 'Customer ID',
        definition: 'A unique identifier for a customer.',
        business_term_owner_id: 1,
        properties: [],
        status,
      })
      expect(wrapper.emitted('created')).toEqual([[]])
    },
  )

  it('disables immediate publication for draft-only authors', async () => {
    // Authors can prepare a Term even when its Glossary requires another person to publish it.
    vi.mocked(getEffectiveCapabilities).mockResolvedValue({
      resource_type: 'business_term',
      create: true,
      publish: false,
    })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(jsonResponse(glossaries)))
    const wrapper = mount(CreateBusinessTermPage, {
      props: { currentUser, initialGlossaryId: 20 },
      attachTo: document.body,
    })
    await flushPromises()
    await wrapper.get('#business-term-status').trigger('click')
    expect(
      document.querySelector<HTMLButtonElement>('#business-term-status-listbox-option-1')?.disabled,
    ).toBe(true)
    wrapper.unmount()
  })

  it('keeps entered content when publication permission is withdrawn before creation', async () => {
    // Permission refreshes must prevent publication without discarding the author's definition.
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(glossaries))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(CreateBusinessTermPage, { props: { currentUser, initialGlossaryId: 20 } })
    await flushPromises()
    await wrapper.get('#business-term-name').setValue('Customer')
    await wrapper.get('#business-term-definition').setValue('A party receiving a service.')
    await chooseSelectOption(wrapper, 'business-term-status', 'Published')
    vi.mocked(getEffectiveCapabilities).mockResolvedValue({
      resource_type: 'business_term',
      create: true,
      publish: false,
    })
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(fetchMock.mock.calls.some(([, options]) => options?.method === 'POST')).toBe(false)
    expect(wrapper.text()).toContain(
      'You do not have permission to publish a business term in this glossary.',
    )
    expect((wrapper.get('#business-term-definition').element as HTMLTextAreaElement).value).toBe(
      'A party receiving a service.',
    )
    wrapper.unmount()
  })

  it('searches parent terms in the selected glossary, selects one, then clears it on glossary change', async () => {
    const availableGlossaries = [
      ...glossaries,
      { ...glossaries[0], id: 21, name: 'Finance glossary' },
    ]
    const fetchMock = vi.fn<(path: string, options?: RequestInit) => Promise<Response>>((path) => {
      if (path.startsWith('/api/glossaries?'))
        return Promise.resolve(jsonResponse(availableGlossaries))
      if (path.startsWith('/api/business-terms?')) {
        const glossaryId = Number(new URLSearchParams(path.split('?')[1]).get('glossary_id'))
        return Promise.resolve(
          jsonResponse([
            {
              id: 44 + glossaryId,
              glossary_id: glossaryId,
              name: glossaryId === 20 ? 'Customer' : 'Finance account',
              definition_preview: 'A term in the selected glossary.',
            },
          ]),
        )
      }
      if (path === '/api/business-terms') return Promise.resolve(jsonResponse({ id: 100 }))
      throw new Error(`Unexpected request: ${path}`)
    })
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(CreateBusinessTermPage, {
      props: { currentUser, initialGlossaryId: 20 },
      attachTo: document.body,
    })
    await flushPromises()

    await wrapper.get('#business-term-parent').trigger('click')
    await flushPromises()
    await setRemoteSearch('business-term-parent-search', 'Customer')
    await new Promise((resolve) => setTimeout(resolve, 220))
    await flushPromises()
    await chooseOpenOption('business-term-parent', 'Customer')

    expect(
      fetchMock.mock.calls.some(([path]) => {
        const query = new URLSearchParams(path.split('?')[1])
        return (
          path.startsWith('/api/business-terms?') &&
          query.get('glossary_id') === '20' &&
          query.get('compact') === 'true' &&
          query.get('limit') === '20'
        )
      }),
    ).toBe(true)
    expect(wrapper.get('#business-term-parent .app-select__value').text()).toBe('Customer')
    await wrapper.get('#business-term-parent').trigger('click')
    await setRemoteSearch('business-term-parent-search', '')
    await wrapper.get('#business-term-parent-clear').trigger('pointerdown')
    await wrapper.get('#business-term-parent-clear').trigger('click')
    expect(wrapper.get('#business-term-parent .app-select__value').text()).toBe(
      'No parent selected',
    )
    await wrapper.get('#business-term-parent').trigger('click')
    await setRemoteSearch('business-term-parent-search', 'Customer')
    await new Promise((resolve) => setTimeout(resolve, 220))
    await flushPromises()
    await chooseOpenOption('business-term-parent', 'Customer')
    await chooseSelectOption(wrapper, 'business-term-glossary', 'Finance glossary')
    expect(wrapper.get('#business-term-parent .app-select__value').text()).toBe(
      'No parent selected',
    )
    await wrapper.get('#business-term-parent').trigger('click')
    await flushPromises()
    await setRemoteSearch('business-term-parent-search', 'Finance')
    await new Promise((resolve) => setTimeout(resolve, 220))
    await flushPromises()
    await chooseOpenOption('business-term-parent', 'Finance account')
    await wrapper.get('#business-term-name').setValue('Account number')
    await wrapper.get('#business-term-definition').setValue('A finance account identifier.')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const [, options] = fetchMock.mock.lastCall as [string, RequestInit]
    expect(JSON.parse(String(options.body))).toMatchObject({
      glossary_id: 21,
      parent_id: 65,
    })
    wrapper.unmount()
  })
})
