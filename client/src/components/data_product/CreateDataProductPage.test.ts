import { ref } from 'vue'
import { agentAvailabilityKey } from '../../composables/useAgentAvailability'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import CreateDataProductPage from './CreateDataProductPage.vue'

// Failed assertions must not leave forms or teleported choices mounted for the next test.
enableAutoUnmount(afterEach)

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
const domain = { id: 10, name: 'Finance', description: 'Finance data', functional_owner_id: 1 }

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

async function choose(wrapper: ReturnType<typeof mount>, id: string, label: string) {
  await wrapper.get(`#${id}`).trigger('click')
  await flushPromises()
  const normalizedLabel = label.toLocaleLowerCase()
  const option = [...document.body.querySelectorAll<HTMLElement>('[role="option"]')].find(
    (element) => element.textContent?.toLocaleLowerCase().includes(normalizedLabel),
  )
  expect(option).toBeTruthy()
  option?.click()
  await flushPromises()
}

afterEach(() => vi.unstubAllGlobals())

describe('CreateDataProductPage', () => {
  it('requires an entered name and domain before drafting a definition', async () => {
    // The creation form sends the typed name and the selected Domain's description.
    const fetchMock = vi.fn(async (path: string, _options?: RequestInit) => {
      if (path.startsWith('/api/domains?')) return jsonResponse([domain])
      if (path.startsWith('/api/users/identities?')) return jsonResponse([currentUser])
      if (path === '/api/data-products/suggest-definition')
        return jsonResponse({ definition: 'Brings together customer account information.' })
      throw new Error(`Unexpected request: ${path}`)
    })
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(CreateDataProductPage, {
      global: { provide: { [agentAvailabilityKey as symbol]: ref(true) } },
      props: { currentUser },
      attachTo: document.body,
    })
    await flushPromises()
    const suggest = () => wrapper.get('.editor-definition-suggest')
    await choose(wrapper, 'data-product-domain', 'Finance')
    expect(wrapper.get('#data-product-domain').text()).toContain('Finance')
    await wrapper.get('#data-product-name').setValue('   ')
    expect(suggest().attributes('disabled')).toBeDefined()
    await wrapper.get('#data-product-name').setValue('Customer accounts')
    await flushPromises()
    expect(suggest().attributes('disabled')).toBeUndefined()
    await suggest().trigger('click')
    await flushPromises()
    const request = fetchMock.mock.calls.find(([path]) => path.endsWith('/suggest-definition'))
    expect(JSON.parse(String(request?.[1]?.body))).toEqual({
      name: 'Customer accounts',
      domain_id: 10,
      domain_name: 'Finance',
      domain_description: 'Finance data',
    })
    expect(wrapper.get<HTMLTextAreaElement>('#data-product-definition').element.value).toBe(
      'Brings together customer account information.',
    )
    expect(fetchMock.mock.calls.some(([path]) => path.endsWith('/ui-creations'))).toBe(false)
  })

  it('submits only supported Data Product fields using real domain and owner IDs', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse([domain]))
      .mockResolvedValueOnce(jsonResponse([currentUser]))
      .mockResolvedValueOnce(
        jsonResponse({
          id: 31,
          name: 'Customer 360',
          icon: 'database',
          definition: 'Trusted customer data.',
          type: 'subject-oriented',
          status: 'ideation',
          update_frequency: 'daily',
          data_product_owner_id: 1,
          domain_id: 10,
          certification_status: false,
          last_updated: '2026-10-13T10:00:00',
        }),
      )
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(CreateDataProductPage, {
      props: { currentUser },
      attachTo: document.body,
    })
    await flushPromises()

    expect(wrapper.get('h1').text()).toBe('Create a data product')
    expect(wrapper.get('#data-product-status').text()).toContain('Ideation')
    await wrapper.get('#data-product-status').trigger('click')
    await flushPromises()
    const statusLabels = [...document.querySelectorAll('[role="option"]')].map(
      (option) => option.textContent,
    )
    expect(statusLabels).toHaveLength(4)
    for (const label of ['Ideation', 'Design', 'Build', 'Published']) {
      expect(statusLabels.some((option) => option?.includes(label))).toBe(true)
    }
    for (const label of ['Contained', 'Retired']) {
      expect(statusLabels.some((option) => option?.includes(label))).toBe(false)
    }
    expect(
      statusLabels.some((option) =>
        option?.includes('Data product idea identified and validated.'),
      ),
    ).toBe(true)
    document.querySelector<HTMLButtonElement>('[role="option"]')!.click()
    await flushPromises()
    await choose(wrapper, 'data-product-status', 'Build')
    expect(wrapper.get('#data-product-status').text()).toContain('Build')
    await choose(wrapper, 'data-product-status', 'Ideation')
    await wrapper.get('#data-product-name').setValue('Customer 360')
    await wrapper.get('#data-product-definition').setValue('Trusted customer data.')
    await choose(wrapper, 'data-product-domain', 'Finance')
    await choose(wrapper, 'data-product-type', 'subject-oriented')
    await choose(wrapper, 'data-product-frequency', 'daily')
    expect(wrapper.get('.data-product-form__metadata').text()).toContain('Not certified')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    const [, requestOptions] = fetchMock.mock.lastCall as [string, RequestInit]
    expect(fetchMock.mock.lastCall?.[0]).toBe('/api/data-products/ui-creations')
    expect(JSON.parse(requestOptions.body as string)).toEqual({
      name: 'Customer 360',
      icon: 'database',
      definition: 'Trusted customer data.',
      type: 'subject-oriented',
      status: 'ideation',
      update_frequency: 'daily',
      data_product_owner_id: 1,
      domain_id: 10,
      certification_status: false,
    })
    expect(wrapper.emitted('created')).toEqual([[31]])
    wrapper.unmount()
  })
})

// A real searchable select and form surround lightweight output fixtures for creation state tests.
const predecessor = {
  id: 30,
  name: 'Portfolio',
  definition: 'Published purpose',
  type: 'subject-oriented',
  status: 'published',
  update_frequency: 'daily',
  data_product_owner_id: 1,
  domain_id: 10,
  certification_status: false,
  icon: 'database',
  family_id: 20,
  major_version: 1,
  publication_method: 'steward_ui',
  current_published_version: '1.0.0',
  ownership_acknowledged: true,
  last_updated: '2026-10-13T10:00:00',
}
function successorFetch(
  options: { conflict?: boolean; delayed?: Promise<Response>; paginated?: boolean } = {},
) {
  // Route by contract rather than request order so stale detail requests can complete independently.
  const fetchMock = vi.fn((input: RequestInfo | URL, _init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost')
    if (url.pathname === '/api/domains') return Promise.resolve(jsonResponse([domain]))
    if (url.pathname === '/api/domains/10') return Promise.resolve(jsonResponse(domain))
    if (url.pathname.includes('/users/')) return Promise.resolve(jsonResponse([currentUser]))
    if (url.pathname === '/api/data-products/predecessor-choices')
      return Promise.resolve(
        jsonResponse({
          items: [
            {
              ...predecessor,
              name:
                options.paginated && url.searchParams.get('offset') === '20'
                  ? 'Portfolio next page'
                  : predecessor.name,
              proposed_version: '2.0.0',
              domain_name: 'Finance',
              environment: 'catalog',
            },
          ],
          total: options.paginated ? 21 : 1,
          offset: Number(url.searchParams.get('offset')),
          limit: 20,
        }),
      )
    if (url.pathname === '/api/data-products/30')
      return options.delayed ?? Promise.resolve(jsonResponse(predecessor))
    if (url.pathname.endsWith('/publication-detail'))
      return Promise.resolve(
        jsonResponse({ next_major: { available: true, version: '2.0.0' }, siblings: [] }),
      )
    if (url.pathname === '/api/asset-types')
      return Promise.resolve(jsonResponse({ items: [{ id: 4, code: 'table', name: 'Dataset' }] }))
    if (url.pathname.endsWith('/assets'))
      return Promise.resolve(
        jsonResponse({
          items: [{ asset: { id: 5, asset_type_id: 4 } }, { asset: { id: 6, asset_type_id: 9 } }],
          total: 2,
        }),
      )
    if (url.pathname === '/api/data-products/ui-creations')
      return Promise.resolve(
        options.conflict
          ? new Response(
              JSON.stringify({
                detail: {
                  code: 'SUCCESSOR_EXISTS',
                  message: 'The immediate successor already exists.',
                  existing_successor: { id: 42, name: 'Existing portfolio' },
                },
              }),
              { status: 409, headers: { 'Content-Type': 'application/json' } },
            )
          : jsonResponse({
              ...predecessor,
              id: 41,
              status: 'build',
              predecessor_id: 30,
              proposed_version: '2.0.0',
              current_published_version: null,
            }),
      )
    throw new Error(`Unexpected request: ${url.pathname}`)
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}
function mountSuccessor() {
  // Output curation has separate component coverage; these tests focus on the creation contract.
  return mount(CreateDataProductPage, {
    props: { currentUser },
    attachTo: document.body,
    global: {
      stubs: {
        DataProductAssetsManager: {
          name: 'DataProductAssetsManager',
          props: ['productId', 'selection', 'domainId'],
          template: '<div>Explicit output selection</div>',
        },
      },
    },
  })
}

it('presents creation radios beside permanent design guidance without adding navigation', async () => {
  successorFetch()
  const wrapper = mountSuccessor()
  await flushPromises()
  const cards = wrapper.findAll('.data-product-creation-card')
  expect(cards).toHaveLength(2)
  expect(cards[0].classes()).toContain('data-product-creation-card--selected')
  expect(cards[1].classes()).not.toContain('data-product-creation-card--selected')
  expect(cards[0].get('input').attributes('aria-describedby')).toBe('independent-description')
  expect(wrapper.get('.data-product-form__section-title').text()).toBe('2. Basic information')
  // Business context precedes staged outputs in the actual keyboard and document order.
  const basic = wrapper.get('.data-product-form__section-title')
  const assets = wrapper.getComponent({ name: 'DataProductAssetsManager' })
  expect(
    basic.element.compareDocumentPosition(assets.element) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy()
  expect(wrapper.find('.glossary-editor-sidebar').exists()).toBe(true)
  expect(wrapper.findAll('.data-product-guide__principles li')).toHaveLength(10)
  expect(wrapper.find('[role="tablist"]').exists()).toBe(false)
  await cards[1].get('input').setValue()
  expect(cards[0].classes()).not.toContain('data-product-creation-card--selected')
  expect(cards[1].classes()).toContain('data-product-creation-card--selected')
  expect(wrapper.find('#data-product-predecessor').exists()).toBe(true)
  expect(wrapper.find('.data-product-guide').exists()).toBe(true)
})

it('stages independent assets without a product ID and submits them for published creation', async () => {
  const fetchMock = successorFetch()
  const wrapper = mountSuccessor()
  await flushPromises()
  const manager = wrapper.getComponent({ name: 'DataProductAssetsManager' })
  expect(manager.isVisible()).toBe(true)
  expect(manager.props('productId')).toBeUndefined()
  manager.vm.$emit('update:selection', [5, 9])
  await flushPromises()
  await wrapper.get('#data-product-name').setValue('Independent portfolio')
  await wrapper.get('#data-product-definition').setValue('An independent purpose')
  await choose(wrapper, 'data-product-domain', 'Finance')
  // A domain choice clears selections made under an earlier or missing domain.
  expect(manager.props('selection')).toEqual([])
  expect(manager.props('domainId')).toBe(10)
  manager.vm.$emit('update:selection', [5, 9])
  await flushPromises()
  await choose(wrapper, 'data-product-type', 'subject-oriented')
  await choose(wrapper, 'data-product-frequency', 'daily')
  await wrapper.get('input[value="successor"]').setValue()
  expect(manager.isVisible()).toBe(false)
  await wrapper.get('input[value="independent"]').setValue()
  expect(manager.isVisible()).toBe(true)
  expect(manager.props('selection')).toEqual([5, 9])
  await choose(wrapper, 'data-product-status', 'Published')
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  const call = fetchMock.mock.calls.find(
    ([url, init]) => String(url).endsWith('/ui-creations') && init?.method === 'POST',
  )
  expect(JSON.parse(call![1]!.body as string)).toMatchObject({
    name: 'Independent portfolio',
    status: 'published',
    exposed_asset_ids: [5, 9],
  })
  expect(JSON.parse(call![1]!.body as string)).not.toHaveProperty('predecessor_id')
  expect(wrapper.emitted('created')).toEqual([[41]])
})

it('pre-fills the predecessor name, keeps the purpose, and preserves subsequent name edits', async () => {
  successorFetch()
  const wrapper = mountSuccessor()
  await flushPromises()
  expect((wrapper.get('input[value="independent"]').element as HTMLInputElement).checked).toBe(true)
  expect(wrapper.find('#data-product-predecessor').exists()).toBe(false)
  await wrapper.get('#data-product-name').setValue('My authored product')
  await wrapper.get('#data-product-definition').setValue('My authored purpose')
  await wrapper.get('input[value="successor"]').setValue()
  await choose(wrapper, 'data-product-predecessor', 'Portfolio')
  expect(wrapper.get('#data-product-proposed-version').element).toHaveProperty('value', '2.0.0')
  expect(wrapper.get('#data-product-proposed-version').attributes('readonly')).toBeDefined()
  expect(wrapper.get('#data-product-name').element).toHaveProperty('value', 'Portfolio')
  expect(wrapper.get('#data-product-definition').element).toHaveProperty(
    'value',
    'My authored purpose',
  )
  await wrapper.get('#data-product-name').setValue('My authored product')
  expect(wrapper.get('#data-product-status').text()).toContain('Build')
  await wrapper.get('input[value="independent"]').setValue()
  expect(wrapper.find('#data-product-proposed-version').exists()).toBe(false)
  expect(wrapper.get('#data-product-name').element).toHaveProperty('value', 'My authored product')
  await wrapper.get('input[value="successor"]').setValue()
  expect(wrapper.find('#data-product-proposed-version').exists()).toBe(false)
})

it.each([false, true])(
  'submits the predecessor entry and explicit outputs; conflict=%s',
  async (conflict) => {
    const fetchMock = successorFetch({ conflict })
    const wrapper = mountSuccessor()
    await flushPromises()
    await wrapper.get('#data-product-name').setValue('My authored product')
    await wrapper.get('#data-product-definition').setValue('My authored purpose')
    await wrapper.get('input[value="successor"]').setValue()
    await choose(wrapper, 'data-product-predecessor', 'Portfolio')
    expect(wrapper.get('#data-product-name').element).toHaveProperty('value', 'Portfolio')
    await wrapper.get('#data-product-name').setValue('My authored product')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const call = fetchMock.mock.calls.find(
      ([url, init]) => String(url).endsWith('/ui-creations') && init?.method === 'POST',
    )
    expect(JSON.parse(call![1]!.body as string)).toMatchObject({
      predecessor_id: 30,
      exposed_asset_ids: [5],
      status: 'build',
      name: 'My authored product',
      definition: 'My authored purpose',
    })
    if (conflict) {
      expect(wrapper.get('[role="alert"]').text()).toContain('successor already exists')
      expect(wrapper.get('a[href="#products/42"]').text()).toContain('Existing portfolio')
      expect(wrapper.get('#data-product-name').element).toHaveProperty(
        'value',
        'My authored product',
      )
      expect(wrapper.emitted('created')).toBeUndefined()
      await wrapper.get('input[value="independent"]').setValue()
      expect(wrapper.text()).not.toContain('successor already exists')
      expect(wrapper.find('a[href="#products/42"]').exists()).toBe(false)
      expect(wrapper.get('#data-product-name').element).toHaveProperty(
        'value',
        'My authored product',
      )
    } else expect(wrapper.emitted('created')).toEqual([[41]])
  },
)

it('ignores a late predecessor response after returning to independent mode', async () => {
  let resolve!: (value: Response) => void
  successorFetch({
    delayed: new Promise<Response>((done) => {
      resolve = done
    }),
  })
  const wrapper = mountSuccessor()
  await flushPromises()
  await wrapper.get('#data-product-name').setValue('Independent product name')
  await wrapper.get('input[value="successor"]').setValue()
  await choose(wrapper, 'data-product-predecessor', 'Portfolio')
  expect(wrapper.text()).toContain('Loading predecessor')
  await wrapper.get('input[value="independent"]').setValue()
  resolve(jsonResponse(predecessor))
  await flushPromises()
  expect(wrapper.get('#data-product-name').element).toHaveProperty(
    'value',
    'Independent product name',
  )
  await wrapper.get('input[value="successor"]').setValue()
  expect(wrapper.find('#data-product-proposed-version').exists()).toBe(false)
})

it('paginates predecessor search without loading the entire catalogue or losing the query', async () => {
  // Result paging remains in the existing searchable picker and shares its abortable request lifecycle.
  const fetchMock = successorFetch({ paginated: true })
  const wrapper = mountSuccessor()
  await flushPromises()
  await wrapper.get('input[value="successor"]').setValue()
  await wrapper.get('#data-product-predecessor').trigger('click')
  await flushPromises()
  const next = [...document.querySelectorAll<HTMLButtonElement>('button')].find(
    (button) => button.textContent?.trim() === 'Next results',
  )!
  expect(next.disabled).toBe(false)
  next.click()
  await flushPromises()
  expect(document.querySelector('[role="option"]')?.textContent).toContain('Portfolio next page')
  expect(fetchMock.mock.calls.some(([url]) => String(url).includes('offset=20'))).toBe(true)
  expect(wrapper.get('#data-product-predecessor').attributes('aria-expanded')).toBe('true')
  const previous = [...document.querySelectorAll<HTMLButtonElement>('button')].find(
    (button) => button.textContent?.trim() === 'Previous results',
  )!
  previous.click()
  await flushPromises()
  expect(document.querySelector('[role="option"]')?.textContent).not.toContain('next page')
})
