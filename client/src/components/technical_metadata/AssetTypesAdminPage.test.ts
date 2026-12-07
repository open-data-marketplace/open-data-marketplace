import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import AssetTypesAdminPage from './AssetTypesAdminPage.vue'

const baseType = {
  id: 1,
  code: 'table',
  name: 'Table',
  description: 'A structured collection of data stored in rows and columns.',
  icon: 'tables',
  is_active: true,
  is_system_default: true,
  sort_order: 5,
  created_at: '2026-01-01T00:00:00',
  updated_at: '2026-01-01T00:00:00',
  asset_count: 1248,
}
const customType = {
  ...baseType,
  id: 2,
  code: 'contract',
  name: 'Contract',
  description: 'A custom contract definition.',
  is_system_default: false,
  sort_order: 20,
  asset_count: 3,
}
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

function stubApi(initial: (typeof baseType)[] = [baseType, customType]) {
  const records = [...initial]
  const fetchMock = vi.fn(async (input: string, init?: RequestInit) => {
    const url = new URL(input, 'http://localhost')
    const path = url.pathname
    if (path === '/api/asset-types' && (!init?.method || init.method === 'GET')) {
      let matches = [...records]
      const search = url.searchParams.get('search')?.toLocaleLowerCase() ?? ''
      const active = url.searchParams.get('active')
      const defaultFilter = url.searchParams.get('system_default')
      if (search)
        matches = matches.filter((item) =>
          `${item.name} ${item.code} ${item.description}`.toLocaleLowerCase().includes(search),
        )
      if (active !== null)
        matches = matches.filter((item) => item.is_active === (active === 'true'))
      if (defaultFilter !== null)
        matches = matches.filter((item) => item.is_system_default === (defaultFilter === 'true'))
      const sortBy = url.searchParams.get('sort_by') ?? 'sort_order'
      const direction = url.searchParams.get('sort_direction') === 'desc' ? -1 : 1
      matches.sort((left, right) => {
        const leftValue = left[sortBy as keyof typeof left]
        const rightValue = right[sortBy as keyof typeof right]
        if (leftValue === rightValue) return left.id - right.id
        return (leftValue < rightValue ? -1 : 1) * direction
      })
      const offset = Number(url.searchParams.get('offset') ?? 0)
      const limit = Number(url.searchParams.get('limit') ?? 12)
      return json({ items: matches.slice(offset, offset + limit), total: matches.length })
    }
    if (path === '/api/asset-types' && init?.method === 'POST') {
      const payload = JSON.parse(String(init.body))
      const created = { ...baseType, ...payload, id: 3, is_system_default: false, asset_count: 0 }
      records.push(created)
      return json(created, 201)
    }
    const pathParts = path.split('/')
    const id = Number(pathParts[pathParts.length - 1])
    const index = records.findIndex((item) => item.id === id)
    if (init?.method === 'PATCH' && index >= 0) {
      records[index] = { ...records[index], ...JSON.parse(String(init.body)) }
      return json(records[index])
    }

    if (init?.method === 'DELETE' && index >= 0) {
      records[index] = { ...records[index], is_active: false }
      return json(records[index])
    }
    return json({ detail: 'Unexpected request' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

function lastRequestUrl(fetchMock: ReturnType<typeof stubApi>): URL {
  const calls = fetchMock.mock.calls
  return new URL(String(calls[calls.length - 1]?.[0]), 'http://localhost')
}

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  document.body.innerHTML = ''
})

describe('AssetTypesAdminPage', () => {
  it('shows API asset type fields and real asset counts', async () => {
    stubApi()
    const wrapper = mount(AssetTypesAdminPage)
    await flushPromises()

    expect(wrapper.get('tbody').text()).toContain('Table')
    expect(wrapper.get('tbody').text()).toContain('1,248')
    expect(wrapper.get('tbody').text()).toContain('contract')
    expect(wrapper.get('tbody').text()).toContain('Yes')
    expect(wrapper.text()).toContain('Showing 1–2 of 2 asset types')
    expect(wrapper.get('caption').text()).toContain('asset counts')
    wrapper.unmount()
  })

  it('searches the API by name, code or description and applies both filters', async () => {
    const fetchMock = stubApi()
    vi.useFakeTimers()
    const wrapper = mount(AssetTypesAdminPage, { attachTo: document.body })
    await flushPromises()

    await wrapper.get('#asset-types-search').setValue('contract')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    expect(wrapper.get('tbody').text()).toContain('Contract')
    expect(lastRequestUrl(fetchMock).searchParams.get('search')).toBe('contract')

    await wrapper.get('#active-filter').trigger('click')
    document.querySelector<HTMLButtonElement>('[role="option"]:nth-child(3)')?.click()
    await flushPromises()
    expect(lastRequestUrl(fetchMock).searchParams.get('active')).toBe('false')

    await wrapper.get('#system-default-filter').trigger('click')
    document.querySelector<HTMLButtonElement>('[role="option"]:nth-child(3)')?.click()
    await flushPromises()
    expect(lastRequestUrl(fetchMock).searchParams.get('system_default')).toBe('false')

    await wrapper.get('button.metadata-clear').trigger('click')
    await vi.advanceTimersByTimeAsync(300)
    await flushPromises()
    expect(lastRequestUrl(fetchMock).searchParams.has('search')).toBe(false)
    expect(lastRequestUrl(fetchMock).searchParams.has('active')).toBe(false)
    expect(lastRequestUrl(fetchMock).searchParams.has('system_default')).toBe(false)
    wrapper.unmount()
  })

  it('sorts and paginates using API totals', async () => {
    const entries = Array.from({ length: 13 }, (_, index) => ({
      ...customType,
      id: index + 1,
      name: `Type ${index + 1}`,
      code: `type_${index + 1}`,
      sort_order: index + 1,
    }))
    const fetchMock = stubApi(entries)
    const wrapper = mount(AssetTypesAdminPage)
    await flushPromises()

    expect(wrapper.get('tbody tr').text()).toContain('Type 1')
    expect(wrapper.text()).toContain('Showing 1–12 of 13 asset types')
    await wrapper.get('thead th:nth-child(1) button').trigger('click')
    await flushPromises()
    expect(lastRequestUrl(fetchMock).searchParams.get('sort_by')).toBe('name')
    await wrapper.get('button[aria-label="Page 2"]').trigger('click')
    await flushPromises()
    expect(lastRequestUrl(fetchMock).searchParams.get('offset')).toBe('12')
    expect(wrapper.text()).toContain('Showing 13–13 of 13 asset types')
    wrapper.unmount()
  })

  it('creates an asset type and keeps the stable code editable only at creation', async () => {
    const fetchMock = stubApi([])
    const wrapper = mount(AssetTypesAdminPage)
    await flushPromises()
    await wrapper.get('button.create-button').trigger('click')
    await wrapper.get('#asset-type-name').setValue('Contract')
    await wrapper.get('#asset-type-code').setValue('contract')
    await wrapper.get('#asset-type-description').setValue('A contract object.')
    await wrapper.get('form.asset-type-form').trigger('submit')
    await flushPromises()

    const post = fetchMock.mock.calls.find(([, init]) => init?.method === 'POST')
    expect(JSON.parse(String(post?.[1]?.body))).toMatchObject({
      name: 'Contract',
      code: 'contract',
      description: 'A contract object.',
    })
    expect(wrapper.find('form.asset-type-form').exists()).toBe(false)
    wrapper.unmount()
  })

  it('keeps system-default types active and offers activation instead of deletion for custom types', async () => {
    stubApi()
    const wrapper = mount(AssetTypesAdminPage)
    await flushPromises()

    await wrapper.get('[aria-label="Edit Table"]').trigger('click')
    expect(wrapper.get('#asset-type-code').attributes('disabled')).toBeDefined()
    expect(wrapper.get('#asset-type-active').attributes('disabled')).toBeDefined()
    expect(wrapper.text()).toContain('System default asset types must remain active.')
    await wrapper.get('button[type="button"].secondary-button').trigger('click')

    const inactiveCustom = { ...customType, is_active: false }
    const activationFetch = stubApi([inactiveCustom])
    const next = mount(AssetTypesAdminPage)
    await flushPromises()
    const menuTrigger = next.get('[aria-label="More actions for Contract"]')
    await menuTrigger.trigger('click')
    expect(next.get('.metadata-overflow__menu').text()).toContain('Activate')
    await next.get('.metadata-overflow__menu button').trigger('click')
    await flushPromises()
    expect(activationFetch.mock.calls.some(([, init]) => init?.method === 'DELETE')).toBe(false)
    expect(
      activationFetch.mock.calls.some(
        ([, init]) => init?.method === 'PATCH' && String(init.body).includes('"is_active":true'),
      ),
    ).toBe(true)
    next.unmount()
    wrapper.unmount()
  })
})
