import { ref } from 'vue'
import { agentAvailabilityKey } from '../../composables/useAgentAvailability'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import EditDataProductPage from './EditDataProductPage.vue'
import { getEffectiveCapabilities } from '../../services/authorization'
import { listDataProductAssets } from '../../services/dataProductAssets'

vi.mock('../../services/dataProductAssets', () => ({ listDataProductAssets: vi.fn() }))
beforeEach(() => {
  vi.mocked(listDataProductAssets).mockResolvedValue({
    items: [],
    total: 5,
    removal_allowed: true,
    removal_blocked_reason: null,
    publication_required: false,
  })
})

vi.mock('./DataProductAssetsManager.vue', () => ({
  default: {
    name: 'DataProductAssetsManager',
    props: ['productId'],
    template: '<div data-testid="asset-manager" />',
  },
}))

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
const product = {
  id: 30,
  name: 'Customer 360',
  icon: 'database',
  definition: 'Trusted customer data.',
  type: 'subject-oriented',
  status: 'published',
  update_frequency: 'daily',
  data_product_owner_id: 1,
  domain_id: 10,
  certification_status: true,
  last_updated: '2026-10-13T10:00:00',
}

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

afterEach(() => vi.unstubAllGlobals())

describe('EditDataProductPage', () => {
  it('uses the unsaved Product name and definition and preserves the draft on failure', async () => {
    // Retrying keeps the author's draft intact until a complete suggestion arrives.
    let suggestions = 0
    const fetchMock = vi.fn(async (path: string, _options?: RequestInit) => {
      if (path.startsWith('/api/domains?')) return jsonResponse([domain])
      if (path.startsWith('/api/users/identities?')) return jsonResponse([currentUser])
      if (path === '/api/data-products/30') return jsonResponse(product)
      if (path === '/api/data-products/suggest-definition') {
        return ++suggestions === 1
          ? new Response(JSON.stringify({ detail: 'Suggestions are busy.' }), {
              status: 503,
              headers: { 'Content-Type': 'application/json' },
            })
          : jsonResponse({ definition: 'Consolidated customer records.' })
      }
      throw new Error(`Unexpected request: ${path}`)
    })
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(EditDataProductPage, {
      global: { provide: { [agentAvailabilityKey as symbol]: ref(true) } },
      props: { productId: 30, currentUser },
      attachTo: document.body,
    })
    await flushPromises()
    const name = wrapper.get('#data-product-name')
    const definition = wrapper.get<HTMLTextAreaElement>('#data-product-definition')
    const suggest = wrapper.get('.editor-definition-suggest')
    await name.setValue('')
    expect(suggest.attributes('disabled')).toBeDefined()
    await name.setValue('Customer records')
    await definition.setValue('A curated view of customer records.')
    await suggest.trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Suggestions are busy.')
    expect(definition.element.value).toBe('A curated view of customer records.')
    await suggest.trigger('click')
    await flushPromises()
    expect(definition.element.value).toBe('Consolidated customer records.')
    const requests = fetchMock.mock.calls.filter(([path]) => path.endsWith('/suggest-definition'))
    expect(requests.map(([, options]) => JSON.parse(String(options?.body)))).toEqual(
      Array(2).fill({
        product_id: 30,
        name: 'Customer records',
        domain_id: 10,
        domain_name: 'Finance',
        domain_description: 'Finance data',
        existing_definition: 'A curated view of customer records.',
      }),
    )
    expect(fetchMock.mock.calls.some(([path]) => path.endsWith('/ui-updates'))).toBe(false)
  })

  it('loads saved data and updates only editable fields', async () => {
    const updated = {
      ...product,
      name: 'Customer 360 curated',
      icon: 'cloud',
      certification_status: true,
    }
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse([domain]))
      .mockResolvedValueOnce(jsonResponse([currentUser]))
      .mockResolvedValueOnce(jsonResponse(product))
      .mockResolvedValueOnce(jsonResponse(updated))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(EditDataProductPage, {
      props: { productId: 30, currentUser },
      attachTo: document.body,
    })
    await flushPromises()

    expect(wrapper.get('h1').text()).toBe('Edit data product')
    expect(wrapper.get('[aria-label="Breadcrumb"]').text()).toContain('Customer 360')
    expect(wrapper.get('[role="tablist"]').text()).toContain('Business context')
    expect(wrapper.get('.data-product-editor__hero-metadata').text()).toContain('Certified')
    expect(wrapper.find('[data-testid="asset-manager"]').exists()).toBe(false)
    await wrapper.get('#data-product-editor-tab-details').trigger('keydown', { key: 'ArrowRight' })
    expect(wrapper.get('#data-product-editor-tab-assets').attributes('aria-selected')).toBe('true')
    await wrapper.get('#data-product-editor-tab-details').trigger('click')
    expect((wrapper.get('#data-product-name').element as HTMLInputElement).value).toBe(
      'Customer 360',
    )
    expect((wrapper.get('#data-product-definition').element as HTMLTextAreaElement).value).toBe(
      'Trusted customer data.',
    )
    expect(wrapper.get('#data-product-domain').text()).toContain('Finance')
    expect(wrapper.get('#data-product-type').text()).toContain('Subject-oriented')
    expect(wrapper.get('#data-product-status').text()).toContain('Published')
    expect(wrapper.get('#data-product-frequency').text()).toContain('Daily')
    expect(wrapper.get('#data-product-owner').text()).toContain('Alice Example')
    expect((wrapper.get('#data-product-last-updated').element as HTMLInputElement).value).toBe(
      '13 Oct 2026',
    )
    expect((wrapper.get('#data-product-last-updated').element as HTMLInputElement).readOnly).toBe(
      true,
    )

    expect(wrapper.find('#data-product-icon-label').exists()).toBe(false)
    expect(wrapper.find('.entity-icon-field').exists()).toBe(false)

    await wrapper.get('#data-product-name').setValue('Customer 360 curated')
    await wrapper.get('#data-product-status').trigger('click')
    await flushPromises()
    const statusOption = [...document.querySelectorAll<HTMLButtonElement>('[role="option"]')].find(
      (option) => option.textContent?.includes('Contained'),
    )
    expect(statusOption?.textContent).toContain('access and dependencies are being managed')
    statusOption!.click()
    await flushPromises()
    expect(wrapper.find('input[type="radio"]').exists()).toBe(false)
    expect(wrapper.get('.certification-field').text()).toContain('Certified')
    await wrapper.get('.data-product-editor__save').trigger('click')
    await flushPromises()

    expect(fetchMock.mock.lastCall?.[0]).toBe('/api/data-products/30/ui-updates')
    const [, requestOptions] = fetchMock.mock.lastCall as [string, RequestInit]
    expect(requestOptions.method).toBe('PUT')
    expect(requestOptions.headers).toMatchObject({ 'If-Match': `"${product.last_updated}"` })
    expect(JSON.parse(requestOptions.body as string)).toEqual({
      name: 'Customer 360 curated',
      status: 'contained',
    })

    expect(wrapper.emitted('saved')).toEqual([[]])
    wrapper.unmount()
  })

  it.each([0, 1, 5])(
    'summarizes %s linked assets and switches tabs without saving edits',
    async (total) => {
      vi.mocked(listDataProductAssets).mockResolvedValue({
        items: [],
        total,
        removal_allowed: true,
        removal_blocked_reason: null,
        publication_required: false,
      })
      const fetchMock = vi
        .fn()
        .mockResolvedValueOnce(jsonResponse([domain]))
        .mockResolvedValueOnce(jsonResponse([currentUser]))
        .mockResolvedValueOnce(jsonResponse(product))
      vi.stubGlobal('fetch', fetchMock)
      const wrapper = mount(EditDataProductPage, {
        props: { productId: 30, currentUser },
        attachTo: document.body,
      })
      await flushPromises()
      const summary = wrapper.get('.data-product-editor__asset-summary')
      expect(summary.text()).toContain(
        total
          ? `${total} data ${total === 1 ? 'asset is' : 'assets are'} linked`
          : 'No data assets are currently linked',
      )
      expect(summary.get('button').text()).toBe(
        total ? `Manage data assets (${total})` : 'Manage data assets',
      )
      expect(wrapper.find('input[type="search"]').exists()).toBe(false)
      expect(wrapper.find('[aria-label^="Filter by"]').exists()).toBe(false)
      expect(wrapper.find('.asset-manager__link').exists()).toBe(false)
      expect(wrapper.text()).not.toContain('Find and link data assets')
      await wrapper.get('#data-product-name').setValue('Unsaved product name')
      await summary.get('button').trigger('click')
      expect(wrapper.get('#data-product-editor-tab-assets').attributes('aria-selected')).toBe(
        'true',
      )
      expect(document.activeElement?.id).toBe('data-product-editor-tab-assets')
      const manager = wrapper.getComponent({ name: 'DataProductAssetsManager' })
      await wrapper.get('#data-product-editor-tab-details').trigger('click')
      expect(wrapper.findComponent({ name: 'DataProductAssetsManager' }).exists()).toBe(true)
      manager.vm.$emit('linked-total', total + 1)
      await flushPromises()
      expect(wrapper.get<HTMLInputElement>('#data-product-name').element.value).toBe(
        'Unsaved product name',
      )
      expect(wrapper.get('.data-product-editor__manage-assets').text()).toBe(
        `Manage data assets (${total + 1})`,
      )
      expect(fetchMock).toHaveBeenCalledTimes(3)
    },
  )

  it('does not present a zero count while loading or after a failed summary read, and retries', async () => {
    let rejectSummary!: (error: Error) => void
    vi.mocked(listDataProductAssets).mockReturnValueOnce(
      new Promise((_, reject) => {
        rejectSummary = reject
      }),
    )
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse([domain]))
        .mockResolvedValueOnce(jsonResponse([currentUser]))
        .mockResolvedValueOnce(jsonResponse(product)),
    )
    const wrapper = mount(EditDataProductPage, { props: { productId: 30, currentUser } })
    await flushPromises()
    expect(wrapper.get('.data-product-editor__asset-summary').text()).toContain(
      'Loading linked data assets',
    )
    expect(wrapper.get('.data-product-editor__manage-assets').text()).toBe('Manage data assets')
    expect(wrapper.text()).not.toContain('No data assets are currently linked')
    rejectSummary(new Error('Unavailable'))
    await flushPromises()
    expect(wrapper.get('.retry-notice').text()).toContain('Linked data assets could not be loaded')
    expect(wrapper.text()).not.toContain('No data assets are currently linked')
    await wrapper.get('.retry-notice button').trigger('click')
    await flushPromises()
    expect(wrapper.get('.data-product-editor__manage-assets').text()).toBe('Manage data assets (5)')
  })
  it('does not overwrite a management update with a delayed summary response', async () => {
    let finishSummary!: (page: Awaited<ReturnType<typeof listDataProductAssets>>) => void
    vi.mocked(listDataProductAssets).mockReturnValueOnce(
      new Promise((resolve) => {
        finishSummary = resolve
      }),
    )
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse([domain]))
        .mockResolvedValueOnce(jsonResponse([currentUser]))
        .mockResolvedValueOnce(jsonResponse(product)),
    )
    const wrapper = mount(EditDataProductPage, { props: { productId: 30, currentUser } })
    await flushPromises()
    await wrapper.get('.data-product-editor__manage-assets').trigger('click')
    wrapper.getComponent({ name: 'DataProductAssetsManager' }).vm.$emit('linked-total', 6)
    finishSummary({
      items: [],
      total: 5,
      removal_allowed: true,
      removal_blocked_reason: null,
      publication_required: false,
    })
    await flushPromises()
    await wrapper.get('#data-product-editor-tab-details').trigger('click')
    expect(wrapper.get('.data-product-editor__manage-assets').text()).toBe('Manage data assets (6)')
  })

  it.each([false, true])(
    'uses the certification capability when saving (allowed: %s)',
    async (allowed) => {
      // Owners without certification rights retain the stored value; authorized users can change it.
      const capabilities = await getEffectiveCapabilities('data_product')
      vi.mocked(getEffectiveCapabilities).mockResolvedValue({ ...capabilities, certify: allowed })
      const fetchMock = vi
        .fn()
        .mockResolvedValueOnce(jsonResponse([domain]))
        .mockResolvedValueOnce(jsonResponse([currentUser]))
        .mockResolvedValueOnce(jsonResponse(product))
        .mockResolvedValueOnce(jsonResponse({ ...product, certification_status: !allowed }))
      vi.stubGlobal('fetch', fetchMock)
      const wrapper = mount(EditDataProductPage, {
        props: { productId: 30, currentUser },
        attachTo: document.body,
      })
      await flushPromises()
      expect(wrapper.findAll('input[type="radio"]')).toHaveLength(allowed ? 2 : 0)
      if (allowed) await wrapper.get('input[type="radio"][value="false"]').setValue()
      else expect(wrapper.get('.certification-field').text()).toContain('Certified')
      await wrapper.get('.data-product-editor__save').trigger('click')
      await flushPromises()
      const [, options] = fetchMock.mock.lastCall as [string, RequestInit]
      expect(JSON.parse(options.body as string)).toEqual(
        allowed ? { certification_status: false } : {},
      )
      wrapper.unmount()
    },
  )

  it('shows required-field errors without submitting incomplete data', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse([domain]))
      .mockResolvedValueOnce(jsonResponse([currentUser]))
      .mockResolvedValueOnce(jsonResponse(product))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(EditDataProductPage, { props: { productId: 30, currentUser } })
    await flushPromises()

    await wrapper.get('#data-product-name').setValue(' ')
    await wrapper.get('form').trigger('submit')

    expect(wrapper.get('#data-product-name').attributes('aria-invalid')).toBe('true')
    expect(wrapper.get('#data-product-name-error').text()).toBe('Enter a data product name.')
    expect(fetchMock).toHaveBeenCalledTimes(3)
  })

  it('cancels without issuing an update', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse([domain]))
      .mockResolvedValueOnce(jsonResponse([currentUser]))
      .mockResolvedValueOnce(jsonResponse(product))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(EditDataProductPage, { props: { productId: 30, currentUser } })
    await flushPromises()

    await wrapper.get('.data-product-editor__cancel').trigger('click')

    expect(wrapper.emitted('cancel')).toEqual([[]])
    expect(fetchMock).toHaveBeenCalledTimes(3)
  })
})

it('shows publication requirements and keeps unsaved product details', async () => {
  // A blocked publication must explain the missing requirements without discarding the draft.
  const message =
    'Cannot publish this data product. Link at least one data asset to this data product. The assigned data product owner must acknowledge ownership through My tasks.'
  const fetchMock = vi
    .fn()
    .mockResolvedValueOnce(jsonResponse([domain]))
    .mockResolvedValueOnce(jsonResponse([currentUser]))
    .mockResolvedValueOnce(jsonResponse(product))
    .mockResolvedValueOnce(new Response(JSON.stringify({ detail: message }), { status: 422 }))
  vi.stubGlobal('fetch', fetchMock)
  const wrapper = mount(EditDataProductPage, {
    props: { productId: 30, currentUser },
    attachTo: document.body,
  })
  await flushPromises()
  await wrapper.get('#data-product-name').setValue('Unsaved publication')
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  expect(wrapper.get('[role="alert"]').text()).toBe(message)
  expect(document.activeElement?.id).toBe('data-product-save-warning')
  expect((wrapper.get('#data-product-name').element as HTMLInputElement).value).toBe(
    'Unsaved publication',
  )
  expect(wrapper.emitted('saved')).toBeUndefined()
})

it('submits published managed edits in one atomic save without a publication callback', async () => {
  const published = {
    ...product,
    current_published_version: '1.0.0',
    publication_method: 'steward_ui',
    major_version: 1,
  }
  const fetchMock = vi
    .fn()
    .mockResolvedValueOnce(jsonResponse([domain]))
    .mockResolvedValueOnce(jsonResponse([currentUser]))
    .mockResolvedValueOnce(jsonResponse(published))
    .mockResolvedValueOnce(
      jsonResponse({
        current_release: { version: '1.0.0' },
        next_major: { version: '2.0.0' },
        permissions: { can_publish: true },
      }),
    )
    .mockResolvedValueOnce(
      jsonResponse({ ...published, name: 'New release title', current_published_version: '1.0.1' }),
    )
  vi.stubGlobal('fetch', fetchMock)
  const wrapper = mount(EditDataProductPage, {
    props: { productId: 30, currentUser },
    attachTo: document.body,
  })
  await flushPromises()
  await wrapper.get('#data-product-name').setValue('New release title')
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  expect(fetchMock).toHaveBeenCalledTimes(5)
  expect(fetchMock.mock.lastCall?.[0]).toBe('/api/data-products/30/ui-updates')
  const options = fetchMock.mock.lastCall?.[1] as RequestInit
  expect(options.method).toBe('PUT')
  expect(JSON.parse(options.body as string)).toEqual({ name: 'New release title' })
  expect(wrapper.emitted('saved')).toEqual([[]])
})

it('finishes first publication after persisting draft asset links', async () => {
  // Draft asset links are saved directly, so their reason cannot leave a completed release pending.
  vi.stubGlobal(
    'fetch',
    vi
      .fn()
      .mockResolvedValueOnce(jsonResponse([domain]))
      .mockResolvedValueOnce(jsonResponse([currentUser]))
      .mockResolvedValueOnce(jsonResponse({ ...product, status: 'build' }))
      .mockResolvedValueOnce(jsonResponse({ ...product, current_published_version: '1.0.0' })),
  )
  const wrapper = mount(EditDataProductPage, {
    props: { productId: 30, currentUser },
    attachTo: document.body,
  })
  await flushPromises()
  await wrapper.get('#data-product-editor-tab-assets').trigger('click')
  wrapper
    .getComponent({ name: 'DataProductAssetsManager' })
    .vm.$emit('stage', [], 'Reconcile the source tables')
  await wrapper.get('#data-product-editor-tab-details').trigger('click')
  await wrapper.get('#data-product-status').trigger('click')
  const published = [...document.querySelectorAll<HTMLButtonElement>('[role="option"]')].find(
    (option) => option.textContent?.startsWith('Published'),
  )
  expect(published).toBeDefined()
  published!.click()
  await flushPromises()
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  expect(wrapper.emitted('saved')).toEqual([[]])
})

it('handles a stale pre-publication client after another steward publishes', async () => {
  const message = 'Data Product cannot transition from published to build'
  const fetchMock = vi
    .fn()
    .mockResolvedValueOnce(jsonResponse([domain]))
    .mockResolvedValueOnce(jsonResponse([currentUser]))
    .mockResolvedValueOnce(jsonResponse({ ...product, status: 'build' }))
    .mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: { code: 'PRODUCT_STATUS_TRANSITION', message } }), {
        status: 409,
      }),
    )
  vi.stubGlobal('fetch', fetchMock)
  const wrapper = mount(EditDataProductPage, {
    props: { productId: 30, currentUser },
    attachTo: document.body,
  })
  await flushPromises()
  await wrapper.get('#data-product-status').trigger('click')
  await flushPromises()
  const build = [...document.querySelectorAll<HTMLButtonElement>('[role="option"]')].find(
    (option) => option.textContent?.startsWith('Build'),
  )
  expect(build).toBeDefined()
  build!.click()
  await flushPromises()
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  expect(wrapper.get('[role="alert"]').text()).toBe(message)
  expect(wrapper.get('#data-product-status').text()).toContain('Build')
  expect(document.activeElement?.id).toBe('data-product-save-warning')
  expect(wrapper.emitted('saved')).toBeUndefined()
})

it.each(['published', 'contained', 'retired'] as const)(
  'removes unsupported lifecycle controls for a released %s product',
  async (status) => {
    // Saved status determines forward actions even when the current release is unchanged.
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse([domain]))
        .mockResolvedValueOnce(jsonResponse([currentUser]))
        .mockResolvedValueOnce(
          jsonResponse({ ...product, status, current_published_version: '1.0.0' }),
        )
        .mockResolvedValueOnce(jsonResponse({ permissions: { can_publish: true } })),
    )
    const wrapper = mount(EditDataProductPage, {
      props: { productId: 30, currentUser },
      attachTo: document.body,
    })
    await flushPromises()
    await wrapper.get('#data-product-status').trigger('click')
    await flushPromises()
    const labels = [...document.querySelectorAll('[role="option"]')].map(
      (option) => option.textContent,
    )
    for (const label of ['Ideation', 'Design', 'Build'])
      expect(labels.some((text) => text?.startsWith(label))).toBe(false)
    expect(labels).toHaveLength(status === 'published' ? 3 : status === 'contained' ? 2 : 1)
    expect(wrapper.text()).toContain('Publish a release to revise the product')
  },
)

it.each([
  [false, true],
  [true, true],
  [false, false],
  [true, false],
])(
  'shows pending owner transfer without replacing published ownership: accepted=%s, nominate=%s',
  async (accepted, canNominate) => {
    const capabilities = await getEffectiveCapabilities('data_product')
    vi.mocked(getEffectiveCapabilities).mockResolvedValue({
      ...capabilities,
      manage_ownership: canNominate,
    })
    // The nominee remains distinct from the accountable owner until a new minor release succeeds.
    const nominee = {
      ...currentUser,
      id: 2,
      username: 'nominee',
      firstname: 'New',
      lastname: 'Owner',
    }
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse([domain]))
      .mockResolvedValueOnce(jsonResponse([currentUser]))
      .mockResolvedValueOnce(
        jsonResponse({
          ...product,
          current_published_version: '1.0.0',
          pending_data_product_owner_id: 2,
          pending_owner_acknowledged: accepted,
        }),
      )
      .mockResolvedValueOnce(jsonResponse([nominee]))
      .mockResolvedValueOnce(
        jsonResponse({
          current_release: { version: '1.0.0' },
          next_major: { version: '2.0.0' },
          permissions: { can_publish: true },
        }),
      )
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(EditDataProductPage, {
      props: { productId: 30, currentUser },
      attachTo: document.body,
    })
    await flushPromises()
    expect(wrapper.text()).toContain(
      accepted
        ? canNominate
          ? 'Save changes to publish the owner transfer as a minor release'
          : 'An administrator can publish the transfer as a minor release'
        : 'The nominated owner must accept through My tasks',
    )
    expect(wrapper.get('#data-product-owner').text()).toContain(
      canNominate ? 'New Owner' : 'Alice Example',
    )
    expect(fetchMock.mock.calls[3]?.[0]).toBe('/api/users/identities?ids=2')
  },
)
