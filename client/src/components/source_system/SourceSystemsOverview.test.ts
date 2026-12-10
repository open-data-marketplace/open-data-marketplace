import profileFixtures from '../../testFixtures/connectorProfiles.json'
import type { ConnectorConfiguration } from '../../services/generated/connector_configuration'
import { confirmAction } from '../../composables/useActionConfirmation'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi, beforeEach } from 'vitest'
import SourceSystemsOverview from './SourceSystemsOverview.vue'
import SourceSystemForm from './SourceSystemForm.vue'
import MarketplaceConfirmationDialog from '../shared/MarketplaceConfirmationDialog.vue'
import { chooseSelectOption, flushAsyncViews } from '../../testUtils'

const system = {
  id: 1,
  code: 'sql_fin',
  name: 'SQL Server Finance',
  source_type: 'sql_server',
  environment: 'production',
  is_active: true,
  description: null,
  external_url: null,
  application_owner_id: null,
  asset_count: 42,
  created_at: '2024-01-01T00:00:00',
  updated_at: '2024-01-01T00:00:00',
}
const filterOptions = {
  connector_configurations: profileFixtures as ConnectorConfiguration[],
  source_types: [
    { code: 'sql_server', name: 'SQL Server' },
    { code: 'oracle', name: 'Oracle' },
  ],
  environments: ['production'],
  data_domains: [
    { id: 8, name: 'Customer' },
    { id: 9, name: 'International' },
  ],
}
const domainHierarchy = [
  { id: 8, name: 'Customer', parent_domain_id: 9 },
  { id: 9, name: 'International', parent_domain_id: null },
]
const json = (body: unknown) =>
  new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })

function stubApi(items = [system]) {
  const fetchMock = vi.fn().mockImplementation(async (url: string, init?: RequestInit) => {
    if (url === '/api/users') return json([])
    if (url.startsWith('/api/domains?')) return json(domainHierarchy)
    if (url.startsWith('/api/application-domains?')) return json([])
    if (url.startsWith('/api/source-systems/management-options'))
      return json({ can_create: true, allow_no_application_domain: true, application_domains: [] })
    if (url.startsWith('/api/source-systems/code-availability'))
      return json({
        code: new URL(url, 'http://localhost').searchParams.get('code'),
        available: true,
      })
    if (url.startsWith('/api/source-systems/filter-options')) return json(filterOptions)
    if (init?.method === 'DELETE') return json({ ...system, is_active: false })
    if (url.startsWith('/api/source-systems')) return json({ items, total: items.length })
    return json({})
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

describe('SourceSystemsOverview', () => {
  it('waits for connector options before initializing a directly opened creation form', async () => {
    const fetchMock = stubApi()
    const existingApi = fetchMock.getMockImplementation()!
    let provideOptions: (response: Response) => void = () => {}
    fetchMock.mockImplementation((url: string, init?: RequestInit) =>
      url.startsWith('/api/source-systems/filter-options')
        ? new Promise<Response>((resolve) => {
            provideOptions = resolve
          })
        : existingApi(url, init),
    )
    const wrapper = mount(SourceSystemsOverview, {
      props: { creating: true },
      global: { stubs: { SourceSystemSetup: true } },
    })
    await flushPromises()
    expect(wrapper.findComponent({ name: 'SourceSystemSetup' }).exists()).toBe(false)
    expect(wrapper.get('[role="status"]').text()).toContain('Loading source system options')
    provideOptions(json(filterOptions))
    await flushPromises()
    expect(
      wrapper.findComponent({ name: 'SourceSystemSetup' }).props('connectorConfigurations'),
    ).toEqual(filterOptions.connector_configurations)
    wrapper.unmount()
  })

  it('opens creation through its own route instead of changing the listing in place', async () => {
    stubApi([])
    const wrapper = mount(SourceSystemsOverview, { props: { canDelete: true } })
    await flushPromises()
    await wrapper.get('.metadata-management__header .create-button').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([
      ['admin/technical-metadata/source-systems/create'],
    ])
    expect(wrapper.find('.metadata-editor').exists()).toBe(false)
    await wrapper.get('.metadata-state .create-button').trigger('click')
    expect(wrapper.emitted('navigate')).toHaveLength(2)
    wrapper.unmount()
  })

  it('opens creation directly and returns to the listing or saved source through navigation', async () => {
    stubApi()
    const wrapper = mount(SourceSystemsOverview, {
      props: { creating: true },
      global: { stubs: { SourceSystemSetup: true } },
    })
    await flushPromises()
    expect(wrapper.find('#source-system-form-title').exists()).toBe(false)
    const setup = wrapper.findComponent({ name: 'SourceSystemSetup' })
    expect(setup.props('system')).toBeNull()
    setup.vm.$emit('cancel')
    expect(wrapper.emitted('navigate')).toEqual([['admin/technical-metadata/source-systems']])
    setup.vm.$emit('saved', system)
    expect(wrapper.emitted('navigate')?.[1]).toEqual(['admin/technical-metadata/source-systems/1'])
    wrapper.unmount()
  })

  it('offers permanent deletion only to Administrators', async () => {
    // Delegated source managers keep activation controls without receiving a destructive action.
    stubApi()
    const wrapper = mount(SourceSystemsOverview, { props: { canDelete: true } })
    await flushPromises()
    expect(wrapper.find('[aria-label="Delete SQL Server Finance"]').exists()).toBe(false)
    await wrapper.setProps({ canDelete: true })
    await wrapper.get('[aria-label="More actions for SQL Server Finance"]').trigger('click')
    expect(wrapper.find('[aria-label="Delete SQL Server Finance"]').exists()).toBe(true)
  })

  it.each([true, false])('confirms deletion with retain assets set to %s', async (retain) => {
    // Retention is the safe default; removing Assets requires clearing the explicit choice.
    const fetchMock = stubApi()
    const wrapper = mount(SourceSystemsOverview, { props: { canDelete: true } })
    await flushPromises()
    await wrapper.get('[aria-label="More actions for SQL Server Finance"]').trigger('click')
    await wrapper.get('[aria-label="Delete SQL Server Finance"]').trigger('click')
    const dialog = wrapper.getComponent(MarketplaceConfirmationDialog)
    const checkbox = document.querySelector<HTMLInputElement>('dialog input[type="checkbox"]')!
    expect(checkbox.checked).toBe(true)
    expect(dialog.props('message')).toContain('will be retained')
    expect(
      wrapper.get('[aria-label="More actions for SQL Server Finance"]').attributes('disabled'),
    ).toBeDefined()
    if (!retain) {
      checkbox.click()
      await flushPromises()
      expect(dialog.props('message')).toContain('will be permanently removed')
    }
    expect(fetchMock.mock.calls.some((call) => call[1]?.method === 'DELETE')).toBe(false)
    dialog.vm.$emit('decide', true)
    await flushPromises()
    expect(
      fetchMock.mock.calls.filter(
        (call) =>
          call[0] === `/api/source-systems/1/permanent?retain_assets=${retain}` &&
          call[1]?.method === 'DELETE',
      ),
    ).toHaveLength(1)
    expect(
      wrapper.get('[aria-label="More actions for SQL Server Finance"]').attributes('disabled'),
    ).toBeUndefined()
    wrapper.unmount()
  })

  it('cancels deletion and restores default retention when reopening after an error', async () => {
    // Cancellation never writes, and failed deletions preserve the Source row for retry.
    const fetchMock = stubApi()
    const wrapper = mount(SourceSystemsOverview, { props: { canDelete: true } })
    await flushPromises()
    const open = async () => {
      // Each attempt begins from the Source actions menu.
      await wrapper.get('[aria-label="More actions for SQL Server Finance"]').trigger('click')
      await wrapper.get('[aria-label="Delete SQL Server Finance"]').trigger('click')
    }
    await open()
    document.querySelector<HTMLInputElement>('dialog input')!.click()
    wrapper.getComponent(MarketplaceConfirmationDialog).vm.$emit('decide', false)
    await flushPromises()
    expect(fetchMock.mock.calls.some((call) => call[1]?.method === 'DELETE')).toBe(false)
    fetchMock.mockImplementation(async (url: string) =>
      url.includes('/permanent')
        ? new Response(JSON.stringify({ detail: 'Source deletion failed' }), { status: 409 })
        : json({}),
    )
    await open()
    expect(document.querySelector<HTMLInputElement>('dialog input')!.checked).toBe(true)
    wrapper.getComponent(MarketplaceConfirmationDialog).vm.$emit('decide', true)
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Source deletion failed')
    expect(wrapper.get('tbody').text()).toContain('SQL Server Finance')
    wrapper.unmount()
  })

  it('lists source systems with real asset counts and labels', async () => {
    stubApi()
    const wrapper = mount(SourceSystemsOverview, { props: { canDelete: true } })
    await flushPromises()
    const row = wrapper.get('tbody tr')
    expect(row.text()).toContain('SQL Server Finance')
    expect(row.text()).toContain('SQL Server')
    expect(row.text()).toContain('production')
    expect(row.text()).toContain('42')
    expect(wrapper.text()).toContain('Showing 1–1 of 1 source system')
    expect(wrapper.find('input[type="password"]').exists()).toBe(false)
  })

  it('shows an empty state', async () => {
    stubApi([])
    const wrapper = mount(SourceSystemsOverview, { props: { canDelete: true } })
    await flushPromises()
    expect(wrapper.text()).toContain('No source systems yet')
    expect(wrapper.text()).toContain(
      'Source systems appear here once they are registered and visible to you.',
    )
  })

  it('starts creation with general information rather than the full connection form', async () => {
    stubApi()
    const wrapper = mount(SourceSystemsOverview, { props: { creating: true } })
    await flushPromises()
    expect(wrapper.text()).toContain("Let's start with the basics")
    expect(wrapper.text()).not.toContain('Connection details')
    expect(wrapper.text()).not.toContain('Scan settings')
    await chooseSelectOption(wrapper, 'source-system-type', 'MySQL')
    expect(wrapper.find('input[type="password"]').exists()).toBe(false)
    expect(wrapper.get('.save-button').text()).toContain('Next')
    expect(wrapper.get('.save-button').attributes('disabled')).toBeDefined()
  })

  it('opens the dedicated edit URL from the listing', async () => {
    stubApi()
    const wrapper = mount(SourceSystemsOverview, { props: { canDelete: true } })
    await flushPromises()
    await wrapper.get('[aria-label="Edit SQL Server Finance"]').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([
      ['admin/technical-metadata/source-systems/1/edit'],
    ])
    expect(wrapper.find('.metadata-editor__header').exists()).toBe(false)
  })

  it('deactivates after confirmation', async () => {
    const fetchMock = stubApi()
    vi.mocked(confirmAction).mockResolvedValue(true)
    const wrapper = mount(SourceSystemsOverview, { props: { canDelete: true } })
    await flushPromises()
    await wrapper.get('[aria-label="More actions for SQL Server Finance"]').trigger('click')
    await wrapper.get('[aria-label="Deactivate SQL Server Finance"]').trigger('click')
    await flushPromises()
    expect(fetchMock.mock.calls.some((call) => call[1]?.method === 'DELETE')).toBe(true)
  })

  it('offers only configured connectors and filters both Unity Catalog storage codes', async () => {
    // Historical API suggestions must not imply additional supported connector configurations.
    const fetchMock = stubApi()
    const wrapper = mount(SourceSystemsOverview, { props: { canDelete: true } })
    await flushPromises()
    await wrapper.get('#type-filter').trigger('click')
    await flushPromises()
    expect(
      [...document.querySelectorAll('#type-filter-listbox [role="option"]')].map((option) =>
        option.textContent?.trim(),
      ),
    ).toEqual(['Type (All)', 'MySQL', 'Unity Catalog (REST)', 'Soda Data Cloud'])
    const unity = [
      ...document.querySelectorAll<HTMLElement>('#type-filter-listbox [role="option"]'),
    ].find((option) => option.textContent?.trim() === 'Unity Catalog (REST)')!
    unity.click()
    await flushPromises()
    const calls = fetchMock.mock.calls.filter(([url]) => url.startsWith('/api/source-systems?'))
    expect(
      new URL(calls[calls.length - 1][0], 'http://localhost').searchParams.getAll('source_types'),
    ).toEqual(['unity_catalog', 'databricks_unity_catalog'])
    wrapper.unmount()
  })

  it('uses server search, all three filters, clearing and sorting', async () => {
    vi.useFakeTimers()
    const fetchMock = stubApi()
    const wrapper = mount(SourceSystemsOverview, { props: { canDelete: true } })
    await flushPromises()
    await wrapper.get('#source-systems-search').setValue('finance')
    await vi.advanceTimersByTimeAsync(300)
    await chooseSelectOption(wrapper, 'type-filter', 'MySQL')
    await chooseSelectOption(wrapper, 'environment-filter', 'production')
    await chooseSelectOption(wrapper, 'status-filter', 'Inactive')
    const lastList = () => {
      const calls = fetchMock.mock.calls.filter(([url]) => url.startsWith('/api/source-systems?'))
      const call = calls[calls.length - 1]
      return new URL(call[0], 'http://localhost').searchParams
    }
    expect(Object.fromEntries(lastList())).toMatchObject({
      search: 'finance',
      source_types: 'mysql',
      environments: 'production',
      active: 'false',
      limit: '12',
      offset: '0',
    })
    await wrapper.get('thead th:nth-child(4) button').trigger('click')
    await flushPromises()
    expect(lastList().get('sort_by')).toBe('asset_count')
    await wrapper.get('thead th:nth-child(4) button').trigger('click')
    await flushPromises()
    expect(lastList().get('sort_direction')).toBe('desc')
    expect(wrapper.get('thead th:nth-child(4)').attributes('aria-sort')).toBe('descending')
    await wrapper.get('.metadata-clear').trigger('click')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    expect(lastList().has('search')).toBe(false)
    expect(lastList().has('source_types')).toBe(false)
    expect(lastList().has('environments')).toBe(false)
    expect(lastList().has('active')).toBe(false)
    expect(lastList().get('sort_by')).toBe('asset_count')
    wrapper.unmount()
  })

  it('paginates with actual totals and resets the page after a filter changes', async () => {
    const fetchMock = vi.fn(async (input: string) => {
      if (input.includes('filter-options')) return json(filterOptions)
      if (input.startsWith('/api/domains?')) return json(domainHierarchy)
      const offset = new URL(input, 'http://localhost').searchParams.get('offset')
      return json({
        items:
          offset === '12' ? [system] : Array.from({ length: 12 }, (_, id) => ({ ...system, id })),
        total: 13,
      })
    })
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(SourceSystemsOverview, { props: { canDelete: true } })
    await flushPromises()
    expect(wrapper.text()).toContain('Showing 1–12 of 13 source systems')
    await wrapper.get('[aria-label="Page 2"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Showing 13–13 of 13 source systems')
    await chooseSelectOption(wrapper, 'status-filter', 'Inactive')
    expect(fetchMock.mock.calls[fetchMock.mock.calls.length - 1]?.[0]).toContain('offset=0')
    wrapper.unmount()
  })

  it('shows load and option errors explicitly and retries both requests', async () => {
    let fail = true
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        if (fail) return new Response(JSON.stringify({ detail: 'Unavailable' }), { status: 503 })
        if (url.startsWith('/api/domains?')) return json(domainHierarchy)
        return json(url.includes('filter-options') ? filterOptions : { items: [system], total: 1 })
      }),
    )
    const wrapper = mount(SourceSystemsOverview, { props: { canDelete: true } })
    await flushPromises()
    expect(wrapper.text()).toContain('Source systems could not be loaded.')
    expect(wrapper.text()).toContain('Source system options could not be loaded.')
    fail = false
    await wrapper.get('[aria-label="Retry loading source systems"]').trigger('click')
    const retryOptions = wrapper
      .findAll('button')
      .find((button) => button.text() === 'Retry options')!
    await retryOptions.trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(wrapper.get('tbody').text()).toContain(system.name)
    wrapper.unmount()
  })

  it('distinguishes no matches from an empty catalogue', async () => {
    vi.useFakeTimers()
    stubApi([])
    const wrapper = mount(SourceSystemsOverview, { props: { canDelete: true } })
    await flushPromises()
    await wrapper.get('#source-systems-search').setValue('missing')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    expect(wrapper.text()).toContain('No source systems match your filters')
    expect(wrapper.findAll('button').some((button) => button.text() === 'Clear filters')).toBe(true)
    wrapper.unmount()
  })

  it('cancels deactivation and allows reactivation from the overflow menu', async () => {
    const fetchMock = stubApi([{ ...system, is_active: false }])
    const wrapper = mount(SourceSystemsOverview, { props: { canDelete: true } })
    await flushPromises()
    await wrapper.get('[aria-label="More actions for SQL Server Finance"]').trigger('click')
    await wrapper.get('[aria-label="Activate SQL Server Finance"]').trigger('click')
    await flushPromises()
    expect(
      fetchMock.mock.calls.some(
        (call) =>
          call[1]?.method === 'PATCH' && call[1]?.body === JSON.stringify({ is_active: true }),
      ),
    ).toBe(true)
    wrapper.unmount()

    const activeFetch = stubApi()
    vi.mocked(confirmAction).mockResolvedValue(false)
    const activeWrapper = mount(SourceSystemsOverview, { props: { canDelete: true } })
    await flushPromises()
    await activeWrapper.get('[aria-label="More actions for SQL Server Finance"]').trigger('click')
    await activeWrapper.get('[aria-label="Deactivate SQL Server Finance"]').trigger('click')
    expect(activeFetch.mock.calls.some((call) => call[1]?.method === 'DELETE')).toBe(false)
    activeWrapper.unmount()
  })

  it('preserves historical types read-only and validates descriptive edits', async () => {
    const fetchMock = stubApi([{ ...system, asset_count: 0 }])
    const wrapper = mount(SourceSystemForm, {
      props: { system: { ...system, asset_count: 0 }, sourceTypes: filterOptions.source_types },
    })
    await flushPromises()
    await wrapper.get('#source-system-name').setValue('Graph Platform')
    await wrapper.get('#source-system-code').setValue('graph_platform')
    await flushPromises()
    expect(wrapper.get('#source-system-type').attributes('disabled')).toBeDefined()
    expect(wrapper.get<HTMLInputElement>('#source-system-type').element.value).toBe('SQL Server')
    expect(wrapper.text()).not.toContain('Add a new source type')
    await wrapper.get('#source-system-url').setValue('javascript:bad')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.text()).toContain('Enter a valid http:// or https:// URL.')
    await wrapper.get('#source-system-url').setValue('https://example.test')
    fetchMock.mockImplementationOnce(
      async () => new Response(JSON.stringify({ detail: 'Name already exists' }), { status: 409 }),
    )
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('Name already exists')
    expect(wrapper.get<HTMLInputElement>('#source-system-name').element.value).toBe(
      'Graph Platform',
    )
    wrapper.unmount()
  })

  it('preserves active status when saving the edit form without an Active control', async () => {
    // Status changes belong to the overview actions; editing source details must preserve that status.
    const fetchMock = stubApi()
    const confirm = vi.mocked(confirmAction).mockClear()
    const wrapper = mount(SourceSystemForm, {
      props: { system, sourceTypes: filterOptions.source_types },
    })
    await flushPromises()
    expect(wrapper.find('#source-system-active').exists()).toBe(false)
    await wrapper.get('#source-system-description').setValue('Updated source description')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(confirm).not.toHaveBeenCalled()
    const patch = fetchMock.mock.calls.find((call) => call[1]?.method === 'PATCH')
    expect(patch).toBeDefined()
    expect(JSON.parse(patch![1].body)).toMatchObject({ description: 'Updated source description' })
    expect(JSON.parse(patch![1].body)).not.toHaveProperty('is_active')
    expect(JSON.parse(patch![1].body)).not.toHaveProperty('code')
    expect(JSON.parse(patch![1].body)).not.toHaveProperty('source_type')
    wrapper.unmount()
  })

  it('keeps action failures visible without claiming that deactivation succeeded', async () => {
    stubApi()
    const wrapper = mount(SourceSystemsOverview, { props: { canDelete: true } })
    await flushPromises()
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () =>
          new Response(JSON.stringify({ detail: 'Source system could not be saved' }), {
            status: 409,
          }),
      ),
    )
    vi.mocked(confirmAction).mockResolvedValue(true)
    await wrapper.get('[aria-label="More actions for SQL Server Finance"]').trigger('click')
    await wrapper.get('[aria-label="Deactivate SQL Server Finance"]').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Source system could not be saved')
    expect(wrapper.get('tbody').text()).toContain('Yes')
    wrapper.unmount()
  })
})

// A domain filter changes discovery, never the administrator's existing authority.
describe('source-system scope filter', () => {
  it('uses the shared Domain tree without changing the other compact filters', async () => {
    const fetcher = stubApi()
    const wrapper = mount(SourceSystemsOverview, { attachTo: document.body })
    await flushPromises()
    await wrapper.get('#type-filter').trigger('click')
    expect(document.querySelector('[role="listbox"]')).not.toBeNull()
    await wrapper.get('#type-filter').trigger('click')
    await wrapper.get('#data-domain-filter').trigger('click')
    await flushAsyncViews()
    expect(document.querySelector('input[type="radio"][value=\'"8"\']')).toBeNull()
    document.querySelector<HTMLButtonElement>('[aria-label="Expand International"]')!.click()
    await flushPromises()
    expect(document.querySelector('input[type="radio"][value=\'"8"\']')).not.toBeNull()
    expect(fetcher.mock.calls.filter(([url]) => url.includes('/source-systems?'))).toHaveLength(1)
    await wrapper.get('#data-domain-filter').trigger('click')
    await chooseSelectOption(wrapper, 'data-domain-filter', 'International')
    await flushPromises()
    expect(fetcher.mock.calls[fetcher.mock.calls.length - 1]?.[0]).toContain('data_domain_id=9')
    await chooseSelectOption(wrapper, 'data-domain-filter', 'Customer')
    await flushPromises()
    expect(fetcher.mock.calls[fetcher.mock.calls.length - 1]?.[0]).toContain('data_domain_id=8')
    await chooseSelectOption(wrapper, 'data-domain-filter', 'Data Domain (All)')
    await flushPromises()
    expect(fetcher.mock.calls[fetcher.mock.calls.length - 1]?.[0]).not.toContain('data_domain_id')
    wrapper.unmount()
  })

  it('shows hierarchy lookup failures through the existing options retry', async () => {
    const fetcher = stubApi()
    const api = fetcher.getMockImplementation()!
    let fail = true
    fetcher.mockImplementation((url: string, init?: RequestInit) =>
      url.startsWith('/api/domains?') && fail
        ? Promise.resolve(
            new Response(JSON.stringify({ detail: 'Domain lookup unavailable' }), { status: 503 }),
          )
        : api(url, init),
    )
    const wrapper = mount(SourceSystemsOverview)
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Domain lookup unavailable')
    expect(wrapper.get('#data-domain-filter').attributes('disabled')).toBeDefined()
    fail = false
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(wrapper.get('#data-domain-filter').attributes('disabled')).toBeUndefined()
    await chooseSelectOption(wrapper, 'data-domain-filter', 'Customer')
    await flushPromises()
    expect(fetcher.mock.calls[fetcher.mock.calls.length - 1]?.[0]).toContain('data_domain_id=8')
    wrapper.unmount()
  })

  it('filters enterprise and domain-specific systems and clears back to all', async () => {
    const fetcher = stubApi()
    const wrapper = mount(SourceSystemsOverview, { props: { canDelete: true } })
    await flushPromises()
    await chooseSelectOption(wrapper, 'data-domain-filter', 'Enterprise Shared Capability')
    await flushPromises()
    expect(fetcher.mock.calls[fetcher.mock.calls.length - 1]?.[0]).toContain('data_domain_id=null')
    await chooseSelectOption(wrapper, 'data-domain-filter', 'Customer')
    await flushPromises()
    expect(fetcher.mock.calls[fetcher.mock.calls.length - 1]?.[0]).toContain('data_domain_id=8')
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Clear all')!
      .trigger('click')
    await flushPromises()
    expect(fetcher.mock.calls[fetcher.mock.calls.length - 1]?.[0]).not.toContain('data_domain_id')
    wrapper.unmount()
  })
})

// Each workflow starts with an independent explicit confirmation response.
vi.mock('../../composables/useActionConfirmation', () => ({ confirmAction: vi.fn() }))
beforeEach(() => vi.mocked(confirmAction).mockResolvedValue(true))

it('hides source creation and configuration actions from non-administrators', async () => {
  // Owners reach source detail to describe and scan it, without configuration shortcuts.
  stubApi()
  const wrapper = mount(SourceSystemsOverview, { props: { canDelete: false } })
  await flushPromises()
  expect(wrapper.find('.create-button').exists()).toBe(false)
  expect(wrapper.find('[aria-label="Edit SQL Server Finance"]').exists()).toBe(false)
  expect(wrapper.find('[aria-label="More actions for SQL Server Finance"]').exists()).toBe(false)
  wrapper.unmount()
})
