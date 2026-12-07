import { getEffectiveCapabilities } from '../../services/authorization'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { User } from '../../services/auth'
import DataAssetEditPage from './DataAssetEditPage.vue'
import { hasUnsavedChanges, resolveUnsavedDecision } from '../../composables/useUnsavedChanges'

vi.mock('../../services/authorization', () => ({ getEffectiveCapabilities: vi.fn() }))
vi.unmock('../../services/tags')
beforeEach(() => {
  // Capabilities are authoritative even when a person's platform role is Guest.
  vi.mocked(getEffectiveCapabilities).mockResolvedValue({ resource_type: 'data_asset', edit: true })
})

const admin: User = {
  id: 1,
  username: 'admin',
  firstname: 'Admin',
  lastname: 'User',
  email: 'admin@example.test',
  role: 'admin',
  is_disabled: false,
  roles_and_responsibilities: [],
}

const currentOwner = {
  id: 7,
  display_name: 'Alex Owner',
  email: 'alex@example.test',
}
const newOwner = {
  id: 8,
  display_name: 'Jane Doe',
  email: 'jane@example.test',
}

function tag(id: number, name: string) {
  return {
    id,
    name,
    slug: name.toLowerCase(),
    is_active: true,
    created_at: '2026-10-19T12:00:00Z',
    updated_at: '2026-10-19T12:00:00Z',
  }
}

function editAsset(overrides: Record<string, unknown> = {}) {
  return {
    id: 5,
    name: 'active_marker',
    display_name: 'Active marker',
    external_qualified_name: 'warehouse.customer.active_marker',
    asset_type: { id: 4, name: 'Column', code: 'column' },
    source_system: { id: 2, name: 'Customer warehouse' },
    status: 'active',
    description: 'Indicates whether the marker is active.',
    owner: null,
    updated_at: '2026-10-19T12:00:00Z',
    ...overrides,
  }
}

function response(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function setup(
  options: {
    asset?: ReturnType<typeof editAsset>
    owners?: (typeof newOwner)[]
    saveStatus?: number
    ownerSearchStatus?: number
    tagSaveStatus?: number
  } = {},
) {
  const asset = options.asset ?? editAsset()
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost')
    if (url.pathname === '/api/classifications/effective/batch') return response([])
    if (url.pathname === '/api/tags/entities/data_asset/5/permissions')
      return response({ can_assign: true, contexts: [] })
    if (url.pathname === '/api/tags/entities/data_asset/5') {
      if (init?.method === 'PATCH')
        return response(
          options.tagSaveStatus
            ? { detail: 'Tags changed. Reload tags.' }
            : { items: [], total: 0 },
          options.tagSaveStatus ?? 200,
        )
      return response({ items: [tag(1, 'Workforce')], total: 1 })
    }
    if (url.pathname === '/api/data-assets/5/edit') {
      return response(asset)
    }
    if (url.pathname === '/api/data-assets/5/logical-link') {
      return response({ version: 'a'.repeat(64), model: null, logical: null, logical_count: 0 })
    }
    if (url.pathname === '/api/users/search') {
      return response(
        options.ownerSearchStatus === 503
          ? { detail: 'Unavailable' }
          : { items: options.owners ?? [newOwner], total: (options.owners ?? [newOwner]).length },
        options.ownerSearchStatus ?? 200,
      )
    }
    if (url.pathname === '/api/data-assets/5' && init?.method === 'PATCH') {
      if (options.saveStatus && options.saveStatus !== 200) {
        return response(
          { detail: options.saveStatus === 404 ? 'Data owner not found' : 'Invalid update' },
          options.saveStatus,
        )
      }
      const payload = JSON.parse(String(init.body)) as {
        description?: string
        data_owner_id?: number | null
      }
      const selected =
        payload.data_owner_id === 8 ? newOwner : payload.data_owner_id === 7 ? currentOwner : null
      return response({
        id: 5,
        description: payload.description ?? asset.description,
        owner: selected,
        updated_at: '2026-10-19T12:05:00Z',
      })
    }
    return response({ detail: 'Not found' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

afterEach(() => vi.unstubAllGlobals())

describe('DataAssetEditPage', () => {
  it('saves tag-only changes using reviewed IDs, without patching unchanged details', async () => {
    const fetchMock = setup()
    const wrapper = mount(DataAssetEditPage, { props: { assetId: 5, currentUser: admin } })
    await flushPromises()
    expect(wrapper.text()).toContain('Workforce')
    await wrapper.get('button[aria-label="Remove Workforce"]').trigger('click')
    expect(
      wrapper.get('button[type="submit"][form="asset-details-form"]').attributes('disabled'),
    ).toBeUndefined()
    await wrapper.get('#asset-details-form').trigger('submit')
    await flushPromises()
    const writes = fetchMock.mock.calls.filter(([, init]) => init?.method === 'PATCH')
    expect(writes).toHaveLength(1)
    expect(String(writes[0]?.[0])).toBe('/api/tags/entities/data_asset/5')
    expect(JSON.parse(String(writes[0]?.[1]?.body))).toEqual({ tag_ids: [], expected_tag_ids: [1] })
    expect(wrapper.emitted('saved')).toEqual([[5]])
    wrapper.unmount()
  })

  it('reports partial saves and retries only unsaved tags, keeping draft protection', async () => {
    const fetchMock = setup({ tagSaveStatus: 409 })
    const wrapper = mount(DataAssetEditPage, { props: { assetId: 5, currentUser: admin } })
    await flushPromises()
    await wrapper.get('#asset-definition').setValue('Updated definition')
    await wrapper.get('button[aria-label="Remove Workforce"]').trigger('click')
    await wrapper.get('#asset-details-form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('Asset details saved, but tags were not saved.')
    expect(wrapper.emitted('saved')).toBeUndefined()
    expect(hasUnsavedChanges.value).toBe(true)
    await wrapper.get('#asset-details-form').trigger('submit')
    await flushPromises()
    expect(
      fetchMock.mock.calls.filter(
        ([url, init]) => url === '/api/data-assets/5' && init?.method === 'PATCH',
      ),
    ).toHaveLength(1)
    const reload = wrapper.findAll('button').find((button) => button.text() === 'Reload tags')!
    await reload.trigger('click')
    resolveUnsavedDecision(true)
    await flushPromises()
    expect(wrapper.text()).toContain('Workforce')
    wrapper.unmount()
  })

  it('does not save tags when the preceding details update fails', async () => {
    const fetchMock = setup({ saveStatus: 422 })
    const wrapper = mount(DataAssetEditPage, { props: { assetId: 5, currentUser: admin } })
    await flushPromises()
    await wrapper.get('#asset-definition').setValue('Updated definition')
    await wrapper.get('button[aria-label="Remove Workforce"]').trigger('click')
    await wrapper.get('#asset-details-form').trigger('submit')
    await flushPromises()
    const writes = fetchMock.mock.calls.filter(([, init]) => init?.method === 'PATCH')
    expect(writes).toHaveLength(1)
    expect(String(writes[0]?.[0])).toBe('/api/data-assets/5')
    expect(wrapper.text()).toContain('Invalid update')
    expect(wrapper.emitted('saved')).toBeUndefined()
    expect(hasUnsavedChanges.value).toBe(true)
    wrapper.unmount()
  })

  it('loads read-only identity and editable values, with save disabled when unchanged', async () => {
    setup({ asset: editAsset({ owner: currentOwner }) })
    const wrapper = mount(DataAssetEditPage, {
      props: { assetId: 5, currentUser: admin },
    })
    await flushPromises()

    expect(wrapper.get('h1').text()).toBe('Edit data asset')
    expect(wrapper.text()).toContain('Active marker')
    expect(wrapper.text()).toContain('warehouse.customer.active_marker')
    expect((wrapper.get('#asset-definition').element as HTMLTextAreaElement).value).toBe(
      'Indicates whether the marker is active.',
    )
    expect(wrapper.get('.person-select__selected').text()).toContain('Alex Owner')
    expect(wrapper.get('#asset-definition-count').text()).toBe('39/1000')
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    expect(wrapper.findAll('input')).toHaveLength(0)
  })

  it('debounces owner search and submits only changed definition and owner', async () => {
    const fetchMock = setup()
    const wrapper = mount(DataAssetEditPage, {
      props: { assetId: 5, currentUser: admin },
    })
    await flushPromises()

    await wrapper.get('#asset-definition').setValue('Updated definition')
    const ownerSearch = wrapper.get('#asset-data-owner')
    await ownerSearch.setValue('Jane')
    await vi.waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/users/search?search=Jane&limit=20&active=true',
        expect.anything(),
      )
    })
    await flushPromises()
    await wrapper.get('#asset-data-owner-option-8').trigger('click')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(fetchMock.mock.calls.find(([, init]) => init?.method === 'PATCH')?.[1]).toMatchObject({
      body: '{"description":"Updated definition","data_owner_id":8}',
    })
    expect(wrapper.emitted('saved')).toEqual([[5]])
    const dirtyChanges = wrapper.emitted('dirty-change') ?? []
    expect(dirtyChanges[dirtyChanges.length - 1]).toEqual([false])
  })

  it('clears an existing owner without changing the definition', async () => {
    const fetchMock = setup({ asset: editAsset({ owner: currentOwner }) })
    const wrapper = mount(DataAssetEditPage, {
      props: { assetId: 5, currentUser: admin },
    })
    await flushPromises()

    await wrapper.get('button[aria-label="Remove Alex Owner selection"]').trigger('click')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(fetchMock.mock.calls.find(([, init]) => init?.method === 'PATCH')?.[1]).toMatchObject({
      body: '{"data_owner_id":null}',
    })
    expect(wrapper.emitted('saved')).toEqual([[5]])
  })

  it('shows owner search failures and an empty search result state', async () => {
    setup({ ownerSearchStatus: 503 })
    const wrapper = mount(DataAssetEditPage, {
      props: { assetId: 5, currentUser: admin },
    })
    await flushPromises()
    await wrapper.get('#asset-data-owner').setValue('Jane')
    await vi.waitFor(() => expect(wrapper.text()).toContain("Users couldn't be loaded"))

    expect(wrapper.get('#asset-data-owner').attributes('aria-expanded')).toBe('true')
    wrapper.unmount()

    setup({ owners: [] })
    const noResults = mount(DataAssetEditPage, {
      props: { assetId: 5, currentUser: admin },
    })
    await flushPromises()
    await noResults.get('#asset-data-owner').setValue('Nobody')
    await vi.waitFor(() => expect(noResults.text()).toContain('No matching users found.'))
  })

  it('keeps the form open and links a rejected owner to the field', async () => {
    const fetchMock = setup({ saveStatus: 404 })
    const wrapper = mount(DataAssetEditPage, {
      props: { assetId: 5, currentUser: admin },
    })
    await flushPromises()
    await wrapper.get('#asset-data-owner').setValue('Jane')
    await vi.waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        '/api/users/search?search=Jane&limit=20&active=true',
        expect.anything(),
      ),
    )
    await flushPromises()
    await wrapper.get('#asset-data-owner-option-8').trigger('click')
    await wrapper.get('#asset-definition').setValue('Updated definition')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(wrapper.get('#asset-data-owner-error').text()).toContain('no longer available')
    expect(wrapper.get('.person-select__clear').attributes('aria-describedby')).toBe(
      'asset-data-owner-error',
    )
    expect(wrapper.find('form').exists()).toBe(true)
  })

  it('hides the form for unauthorized users and reports missing assets', async () => {
    const guest: User = {
      ...admin,
      id: 2,
      role: 'guest',
      is_disabled: false,
      roles_and_responsibilities: [
        {
          id: 1,
          role: 'steward',
          role_label: 'Steward',
          description: 'Responsible for data stewardship within the domain.',
          domain: { id: 10, name: 'Finance' },
        },
      ],
    }
    vi.mocked(getEffectiveCapabilities).mockResolvedValue({
      resource_type: 'data_asset',
      edit: false,
    })
    const unauthorized = mount(DataAssetEditPage, {
      props: { assetId: 5, currentUser: guest },
    })
    await flushPromises()
    expect(unauthorized.get('h1').text()).toBe('Access denied')
    expect(unauthorized.find('form').exists()).toBe(false)
    unauthorized.unmount()

    vi.stubGlobal(
      'fetch',
      vi.fn(() => Promise.resolve(response({ detail: 'Asset not found' }, 404))),
    )
    vi.mocked(getEffectiveCapabilities).mockResolvedValue({
      resource_type: 'data_asset',
      edit: true,
    })
    const missing = mount(DataAssetEditPage, {
      props: { assetId: 404, currentUser: admin },
    })
    await flushPromises()
    expect(missing.get('h1').text()).toBe('Data asset not found')
    expect(missing.find('form').exists()).toBe(false)
  })
})

it('allows a Guest with inherited custody to edit and preserves the draft after revocation', async () => {
  // Custody comes from current server capabilities, never from an admin or steward role shortcut.
  setup({ saveStatus: 403 })
  const wrapper = mount(DataAssetEditPage, {
    props: { assetId: 5, currentUser: { ...admin, role: 'guest' } },
  })
  await flushPromises()
  expect(getEffectiveCapabilities).toHaveBeenCalledWith('data_asset', { resourceId: 5 })
  expect(wrapper.find('form').exists()).toBe(true)
  await wrapper.get('textarea').setValue('Custodian definition')
  await wrapper.get('form').trigger('submit')
  await flushPromises()
  expect(wrapper.text()).toContain('Your entered values are kept')
  expect(wrapper.get('textarea').element.value).toBe('Custodian definition')
  expect(wrapper.get('.data-asset-edit-primary').attributes('disabled')).toBeDefined()
  wrapper.unmount()
})
