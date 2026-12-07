import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { chooseSelectOption } from '../../testUtils'
import RecentActivityPage from './RecentActivityPage.vue'
import ActivityFeed from './ActivityFeed.vue'
import { viewReturnRoute } from '../../composables/usePersistentViewState'

enableAutoUnmount(afterEach)

const activities = [
  {
    id: 1,
    user_id: 7,
    entity_type: 'data_product',
    entity_id: 3,
    event_type: 'view',
    timestamp: '2026-10-16T10:00:00',
    entity_name: 'Customer 360',
    glossary_id: null,
  },
  {
    id: 2,
    user_id: 7,
    entity_type: 'domain',
    entity_id: 4,
    event_type: 'favorite',
    timestamp: '2026-10-15T10:00:00',
    entity_name: 'Customer',
    glossary_id: null,
  },
]
const feed = {
  items: activities,
  total: 2,
  summary: { views: 3, opens: 1, favorites: 2, search_clicks: 4 },
}

function response(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status })
}

beforeEach(() => {
  // Each visit starts with its own browsing context, independent of earlier tests.
  window.history.replaceState(null, '', '#activity')
  sessionStorage.clear()
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(response(feed)))
})

afterEach(() => {
  window.history.replaceState(null, '', '/')
  sessionStorage.clear()
  vi.unstubAllGlobals()
})

describe('RecentActivityPage', () => {
  it('restores bookmarked controls and pagination in the first feed request', async () => {
    // Returning to activity must keep both the selected results and the user's place in them.
    const destination = '#activity?q=Customer&type=favorite&days=all&page=1'
    window.history.replaceState(null, '', destination)
    const wrapper = mount(RecentActivityPage)
    const fetch = vi.mocked(globalThis.fetch)
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(1))

    const query = new URL(String(fetch.mock.calls[0][0]), location.origin).searchParams
    expect(Object.fromEntries(query)).toEqual({
      offset: '20',
      limit: '20',
      days: '0',
      event_type: 'favorite',
      search: 'Customer',
    })
    expect(wrapper.get('input[type="search"]').element).toHaveProperty('value', 'Customer')
    expect(wrapper.getComponent(ActivityFeed).props('page')).toBe(1)
    wrapper.unmount()

    // Bare in-app return links resume the same context as an explicit history entry.
    window.history.replaceState(null, '', '#products')
    expect(viewReturnRoute('#activity')).toBe(destination)
    window.history.replaceState(null, '', destination)
    const restored = mount(RecentActivityPage)
    expect(restored.getComponent(ActivityFeed).props('page')).toBe(1)
  })

  it('uses defaults for invalid activity selectors and page numbers', async () => {
    // Hand-edited bookmarks must never send unsupported filters or negative offsets to the API.
    window.history.replaceState(null, '', '#activity?type=invalid&days=-1&page=-2')
    const wrapper = mount(RecentActivityPage)
    const fetch = vi.mocked(globalThis.fetch)
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(1))
    expect(String(fetch.mock.calls[0][0])).toContain('offset=0&limit=20&days=30')
    expect(String(fetch.mock.calls[0][0])).not.toContain('event_type=')
    expect(location.hash).toBe('#activity')
    expect(wrapper.getComponent(ActivityFeed).props('page')).toBe(0)
  })

  it('resets the restored page when filters change and clears remembered controls', async () => {
    // New filters start at the first result; clearing them must not resurrect an old bookmark.
    window.history.replaceState(null, '', '#activity?q=Customer&type=favorite&days=all&page=1')
    const wrapper = mount(RecentActivityPage)
    await vi.waitFor(() => expect(wrapper.findAll('.activity-row')).toHaveLength(2))
    const historyLength = history.length
    await wrapper.get('input[type="search"]').setValue('Domain')
    expect(wrapper.getComponent(ActivityFeed).props('page')).toBe(0)
    expect(location.hash).toBe('#activity?q=Domain&type=favorite&days=all')
    expect(history.length).toBe(historyLength)

    wrapper.getComponent(ActivityFeed).vm.$emit('clearFilters')
    await flushPromises()
    expect(location.hash).toBe('#activity')
    expect(viewReturnRoute('#activity')).toBe('#activity')
  })

  it('shows activity totals, timeline entries, and navigates to an entity', async () => {
    const wrapper = mount(RecentActivityPage)
    await vi.waitFor(() => expect(wrapper.findAll('.activity-row')).toHaveLength(2))

    expect(wrapper.findAll('.activity-stat__value').map((value) => value.text())).toEqual([
      '3',
      '1',
      '2',
      '4',
    ])
    expect(wrapper.text()).toContain('Viewed a data product')
    expect(wrapper.text()).toContain('Added to favorites')

    await wrapper.get('.activity-row__cta').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['products/3']])
    await wrapper.get('.activity-discovery-card__link').trigger('click')
    expect(wrapper.emitted('navigate')?.[1]).toEqual(['products'])
  })

  it('shows catalogue changes and never links a deleted record', async () => {
    // A retained delete reference stays inert even if an unexpected name accompanies it.
    const [product, domain] = activities
    const fetch = vi.mocked(globalThis.fetch)
    fetch.mockImplementation(async () =>
      response({
        ...feed,
        items: [
          { ...product, id: -1, event_type: 'update' },
          { ...domain, id: -2, event_type: 'delete' },
        ],
      }),
    )
    const wrapper = mount(RecentActivityPage)
    await vi.waitFor(() => expect(wrapper.findAll('.activity-row')).toHaveLength(2))
    const [edited, deleted] = wrapper.findAll('.activity-row')
    expect(edited?.text()).toContain('Edited a data product')
    expect(deleted?.text()).toContain('Deleted a domain')
    expect(deleted?.text()).toContain('domain #4')
    expect(deleted?.findAll('button, a')).toHaveLength(0)
    await edited?.get('.activity-row__cta').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['products/3']])

    await chooseSelectOption(wrapper, 'activity-type-filter', 'Deleted')
    await vi.waitFor(() => expect(String(fetch.mock.lastCall?.[0])).toContain('event_type=delete'))
    expect(location.hash).toBe('#activity?type=delete')
  })

  it('combines search, activity type, and date range in feed requests', async () => {
    const fetch = vi.mocked(globalThis.fetch)
    const wrapper = mount(RecentActivityPage)
    await vi.waitFor(() => expect(wrapper.findAll('.activity-row')).toHaveLength(2))

    await wrapper.get('input[type="search"]').setValue('Customer')
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(2))
    expect(String(fetch.mock.calls[1][0])).toContain('search=Customer')

    await chooseSelectOption(wrapper, 'activity-type-filter', 'Added to favorites')
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(3))
    expect(String(fetch.mock.calls[2][0])).toContain('event_type=favorite')

    await chooseSelectOption(wrapper, 'activity-date-range', 'All time')
    await vi.waitFor(() => expect(fetch).toHaveBeenCalledTimes(4))
    expect(String(fetch.mock.calls[3][0])).toContain('days=0')
    expect(String(fetch.mock.calls[3][0])).toContain('search=Customer')
    expect(String(fetch.mock.calls[3][0])).toContain('event_type=favorite')
  })

  it('shows the empty state and clears filters when no records match', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        response({
          items: [],
          total: 0,
          summary: { views: 0, opens: 0, favorites: 0, search_clicks: 0 },
        }),
      ),
    )
    const wrapper = mount(RecentActivityPage)
    await flushPromises()
    await vi.waitFor(() =>
      expect(wrapper.get('.activity-empty-state h3').text()).toBe('No activity yet'),
    )

    await wrapper.get('input[type="search"]').setValue('missing')
    await vi.waitFor(() =>
      expect(wrapper.get('.activity-empty-state h3').text()).toBe('No matching activity'),
    )
    await wrapper.get('.activity-empty-state button').trigger('click')
    expect(wrapper.get('input[type="search"]').element).toHaveProperty('value', '')
  })

  it('keeps the page shell and retry control visible on API errors', async () => {
    const fetch = vi.fn().mockResolvedValue(response({ detail: 'Unavailable' }, 500))
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(RecentActivityPage)
    await vi.waitFor(() => expect(wrapper.get('.activity-error').text()).toContain('Unavailable'))

    fetch.mockResolvedValue(response(feed))
    await wrapper.get('.activity-error button').trigger('click')
    await vi.waitFor(() => expect(wrapper.findAll('.activity-row')).toHaveLength(2))
    expect(fetch).toHaveBeenCalledTimes(2)
  })

  it('uses the marketplace support dialog through the page event', async () => {
    const wrapper = mount(RecentActivityPage)
    await flushPromises()
    await wrapper.get('.activity-help-card button').trigger('click')
    expect(wrapper.emitted('support')).toHaveLength(1)
  })
})
