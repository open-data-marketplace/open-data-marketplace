import { ref } from 'vue'
import { agentAvailabilityKey } from '../../composables/useAgentAvailability'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import BusinessTermEditorPage from './BusinessTermEditorPage.vue'
import { chooseSelectOption } from '../../testUtils'

const user = {
  id: 1,
  username: 'alice',
  firstname: 'Alice',
  lastname: 'Example',
  email: 'alice@example.test',
  role: 'guest' as const,
  is_disabled: false,
  roles_and_responsibilities: [],
}
const glossaries = [
  {
    id: 20,
    name: 'Customer glossary',
    description: 'Glossary context',
    domain_id: 10,
    glossary_owner_id: 1,
  },
  {
    id: 21,
    name: 'Finance glossary',
    description: 'Finance context',
    domain_id: 11,
    glossary_owner_id: 1,
  },
]

function json(body: unknown, status = 200) {
  // Exercise the real client transport with the API's documented JSON contracts.
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function setup(
  suggestion: () => Promise<Response> = async () => json({ definition: 'An AI definition.' }),
  available = true,
) {
  // Different glossary and domain descriptions catch incorrect context selection.
  const fetchMock = vi.fn(async (path: string, _options?: RequestInit) => {
    if (path.startsWith('/api/glossaries?')) return json(glossaries)
    if (path === '/api/domains/10')
      return json({
        id: 10,
        name: 'Customer relationships',
        description: 'Insurance customers and their relationships.',
      })
    if (path === '/api/domains/11')
      return json({ id: 11, name: 'Finance', description: 'Financial reporting and accounts.' })
    if (path === '/api/business-terms/suggest-definition') return suggestion()
    throw new Error(`Unexpected request: ${path}`)
  })
  vi.stubGlobal('fetch', fetchMock)
  const wrapper = mount(BusinessTermEditorPage, {
    global: { provide: { [agentAvailabilityKey as symbol]: ref(available) } },
    props: { currentUser: user, initialGlossaryId: 20 },
  })
  return { wrapper, fetchMock }
}

afterEach(() => vi.unstubAllGlobals())

describe('Business term definition suggestions', () => {
  it('requires a name and fills only the definition using the selected domain', async () => {
    // A suggestion neither changes ownership/status nor saves the Business term.
    const { wrapper, fetchMock } = setup()
    await flushPromises()
    expect(wrapper.get('.business-term-suggest').attributes('disabled')).toBeDefined()
    await chooseSelectOption(wrapper, 'business-term-glossary', 'Finance glossary')
    await wrapper.get('#business-term-name').setValue(' Revenue ')
    await wrapper.get('.business-term-suggest').trigger('click')
    await flushPromises()
    const calls = fetchMock.mock.calls.filter(([path]) => path.endsWith('/suggest-definition'))
    expect(calls).toHaveLength(1)
    expect(JSON.parse(calls[0][1]!.body as string)).toEqual({
      glossary_id: 21,
      name: 'Revenue',
      domain_name: 'Finance',
      domain_description: 'Financial reporting and accounts.',
    })
    expect((wrapper.get('#business-term-definition').element as HTMLTextAreaElement).value).toBe(
      'An AI definition.',
    )
    expect((wrapper.get('#business-term-name').element as HTMLInputElement).value).toBe(' Revenue ')
    expect(wrapper.get('#business-term-status').text()).toContain('Draft')
    expect(wrapper.get('#business-term-owner').text()).toContain('Alice Example')
    expect(wrapper.get('#business-term-suggestion-status').text()).toContain('Review and edit')
    expect(fetchMock.mock.calls.some(([path]) => path === '/api/business-terms')).toBe(false)
    wrapper.unmount()
  })

  it('locks definition and context and blocks duplicate suggestions and saving while waiting', async () => {
    // Authors cannot overwrite newer typing or save while a suggestion is still arriving.
    let resolve!: (response: Response) => void
    const pending = new Promise<Response>((done) => {
      resolve = done
    })
    const { wrapper, fetchMock } = setup(() => pending)
    await flushPromises()
    await wrapper.get('#business-term-name').setValue('Customer')
    await wrapper.get('#business-term-definition').setValue('Existing definition')
    await wrapper.get('.business-term-suggest').trigger('click')
    await flushPromises()
    expect(wrapper.get('.business-term-suggest').text()).toBe('Suggesting...')
    for (const selector of [
      '.business-term-suggest',
      '#business-term-definition',
      '#business-term-name',
      '#business-term-glossary',
      '.save-button',
    ]) {
      expect(wrapper.get(selector).attributes('disabled')).toBeDefined()
    }
    await wrapper.get('form').trigger('submit')
    await wrapper.get('.business-term-suggest').trigger('click')
    const calls = fetchMock.mock.calls.filter(([path]) => path.endsWith('/suggest-definition'))
    expect(calls).toHaveLength(1)
    expect(JSON.parse(calls[0][1]!.body as string)).toMatchObject({
      existing_definition: 'Existing definition',
    })
    resolve(json({ definition: 'Suggested definition' }))
    await flushPromises()
    expect(wrapper.get('#business-term-definition').attributes('disabled')).toBeUndefined()
    await wrapper.get('#business-term-definition').setValue('Reviewed definition')
    expect((wrapper.get('#business-term-definition').element as HTMLTextAreaElement).value).toBe(
      'Reviewed definition',
    )
    wrapper.unmount()
  })

  it('preserves the existing definition on failure and allows retry', async () => {
    // Provider errors stay beside Definition and do not erase the author's work.
    let attempts = 0
    const { wrapper } = setup(async () =>
      ++attempts === 1
        ? json({ detail: 'AI definition suggestions are busy. Please try again later.' }, 503)
        : json({ definition: 'Retried definition' }),
    )
    await flushPromises()
    await wrapper.get('#business-term-name').setValue('Customer')
    await wrapper.get('#business-term-definition').setValue('Existing definition')
    await wrapper.get('.business-term-suggest').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('busy')
    expect((wrapper.get('#business-term-definition').element as HTMLTextAreaElement).value).toBe(
      'Existing definition',
    )
    await wrapper.get('.business-term-suggest').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect((wrapper.get('#business-term-definition').element as HTMLTextAreaElement).value).toBe(
      'Retried definition',
    )
    wrapper.unmount()
  })

  it('does not call OpenAI when data domain context cannot be loaded', async () => {
    // Missing context produces a retryable error rather than a generic definition.
    const { wrapper, fetchMock } = setup()
    await flushPromises()
    fetchMock.mockResolvedValueOnce(json({ detail: 'Domain unavailable' }, 503))
    await wrapper.get('#business-term-name').setValue('Customer')
    await wrapper.get('.business-term-suggest').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('Domain unavailable')
    expect(fetchMock.mock.calls.some(([path]) => path.endsWith('/suggest-definition'))).toBe(false)
    wrapper.unmount()
  })

  it('cancels the pending suggestion when the author leaves the editor', async () => {
    // A delayed response belongs to the requesting editor, never the next page.
    const { wrapper, fetchMock } = setup(() => new Promise(() => {}))
    await flushPromises()
    await wrapper.get('#business-term-name').setValue('Customer')
    await wrapper.get('.business-term-suggest').trigger('click')
    await flushPromises()
    const signal = fetchMock.mock.calls.find(([path]) => path.endsWith('/suggest-definition'))![1]!
      .signal
    wrapper.unmount()
    expect(signal?.aborted).toBe(true)
  })
})

it('hides definition assistance when generation is unavailable', async () => {
  // Authors can still enter definitions without sending requests to the provider.
  const { wrapper, fetchMock } = setup(undefined, false)
  await flushPromises()
  expect(wrapper.find('.business-term-suggest').exists()).toBe(false)
  expect(wrapper.find('#business-term-suggestion-status').exists()).toBe(false)
  expect(wrapper.find('#business-term-definition').exists()).toBe(true)
  expect(fetchMock.mock.calls.some(([path]) => path.includes('suggest-definition'))).toBe(false)
  wrapper.unmount()
})
