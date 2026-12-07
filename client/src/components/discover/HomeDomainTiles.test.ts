import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import HomeDomainTiles from './HomeDomainTiles.vue'

function response(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status })
}

afterEach(() => vi.unstubAllGlobals())

describe('HomeDomainTiles', () => {
  it('shows loading followed by the exact empty state', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response([])))
    const wrapper = mount(HomeDomainTiles)
    expect(wrapper.get('[role="status"]').text()).toBe('Loading domains...')
    await flushPromises()
    expect(wrapper.text()).toContain('No domains exist.')
  })

  it('renders a name and description tile for every domain across pages', async () => {
    const domains = Array.from({ length: 100 }, (_, index) => ({
      id: index + 1,
      name: `Domain ${index + 1}`,
      description: `Description ${index + 1}`,
      functional_owner_id: 1,
    }))
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(response(domains))
      .mockResolvedValueOnce(
        response([
          { id: 101, name: 'Last domain', description: 'Last description', functional_owner_id: 1 },
        ]),
      )
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(HomeDomainTiles)
    await flushPromises()
    expect(wrapper.findAll('article')).toHaveLength(101)
    expect(wrapper.findAll('article')[100].get('h3').text()).toBe('Last domain')
    expect(wrapper.findAll('article')[100].get('p').text()).toBe('Last description')
    expect(fetchMock).toHaveBeenLastCalledWith(
      '/api/domains?offset=100&limit=100',
      expect.objectContaining({ method: 'GET' }),
    )
  })

  it('retries a failed domain request without displaying an empty state', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(response({ detail: 'Unavailable' }, 500))
        .mockResolvedValueOnce(response([])),
    )
    const wrapper = mount(HomeDomainTiles)
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toBe('Unavailable')
    expect(wrapper.text()).not.toContain('No domains exist.')
    await wrapper.get('button').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('No domains exist.')
  })

  it('emits the selected domain through the tile button', async () => {
    const domain = { id: 1, name: 'Finance', description: 'Financial data', functional_owner_id: 1 }
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response([domain])))
    const wrapper = mount(HomeDomainTiles)
    await flushPromises()
    const button = wrapper.get('button[aria-label="Open Finance"]')
    expect(button.attributes('type')).toBe('button')
    await button.trigger('click')
    expect(wrapper.emitted('select')).toEqual([[domain]])
  })

  it('searches names and descriptions and clears unmatched searches', async () => {
    const domains = [
      { id: 1, name: 'Finance', description: 'Annual reporting', functional_owner_id: 1 },
      { id: 2, name: 'Risk', description: 'Risk assessments', functional_owner_id: 1 },
    ]
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(domains)))
    const wrapper = mount(HomeDomainTiles)
    await flushPromises()
    await wrapper.get('input[type="search"]').setValue('REPORTING')
    expect(wrapper.findAll('article')).toHaveLength(1)
    expect(wrapper.get('article h3').text()).toBe('Finance')
    await wrapper.get('input[type="search"]').setValue('missing')
    expect(wrapper.text()).toContain('No matching domains.')
    await wrapper.get('.no-results button').trigger('click')
    expect(wrapper.findAll('article')).toHaveLength(2)
  })
})
