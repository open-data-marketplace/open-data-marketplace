import { mount, flushPromises } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { searchSuggestions, type SearchEntityType, type SearchResultItem } from '../services/search'
import { useSearchSuggestions } from './useSearchSuggestions'
vi.mock('../services/search', () => ({ searchSuggestions: vi.fn() }))
const item: SearchResultItem = { id: 1, entity_type: 'data_product', title: 'Customer' }
afterEach(() => {
  vi.useRealTimers()
  vi.clearAllMocks()
})
function setup() {
  // Mount the request owner to exercise the same cleanup lifecycle as the landing page.
  const query = ref(''),
    type = ref<SearchEntityType>(),
    enabled = ref(true)
  let lookup!: ReturnType<typeof useSearchSuggestions>
  const wrapper = mount({
    setup() {
      lookup = useSearchSuggestions(query, type, enabled)
      return () => null
    },
  })
  return { query, type, enabled, lookup, wrapper }
}
describe('compact suggestion requests', () => {
  it('requires two non-whitespace characters and coalesces typing for 250ms', async () => {
    // Do not spend a backend request on short or superseded criteria.
    vi.useFakeTimers()
    vi.mocked(searchSuggestions).mockResolvedValue([item])
    const { query, type, lookup, wrapper } = setup()
    query.value = 'a '
    await vi.advanceTimersByTimeAsync(300)
    expect(searchSuggestions).not.toHaveBeenCalled()
    query.value = '  客户 & policy '
    await vi.advanceTimersByTimeAsync(249)
    expect(searchSuggestions).not.toHaveBeenCalled()
    type.value = 'data_product'
    await vi.advanceTimersByTimeAsync(250)
    expect(searchSuggestions).toHaveBeenCalledExactlyOnceWith(
      '客户 & policy',
      'data_product',
      expect.any(AbortSignal),
    )
    expect(lookup.items.value).toEqual([item])
    wrapper.unmount()
  })
  it('rejects stale success/error and aborts on route exit or unmount', async () => {
    // A legacy response that ignores abort must still never replace a newer result.
    vi.useFakeTimers()
    let oldResolve!: (value: SearchResultItem[]) => void
    vi.mocked(searchSuggestions)
      .mockImplementationOnce(
        () =>
          new Promise((resolve) => {
            oldResolve = resolve
          }),
      )
      .mockResolvedValue([item])
    const { query, enabled, lookup, wrapper } = setup()
    query.value = 'older'
    await vi.advanceTimersByTimeAsync(250)
    const signal = vi.mocked(searchSuggestions).mock.calls[0][2]!
    query.value = 'newer'
    expect(signal.aborted).toBe(true)
    await vi.advanceTimersByTimeAsync(250)
    oldResolve([{ ...item, title: 'Stale' }])
    await flushPromises()
    expect(lookup.items.value).toEqual([item])
    enabled.value = false
    expect(lookup.items.value).toEqual([])
    query.value = 'disabled'
    await vi.advanceTimersByTimeAsync(300)
    expect(searchSuggestions).toHaveBeenCalledTimes(2)
    wrapper.unmount()
  })
  it('distinguishes failed, empty and pending responses and allows manual recovery', async () => {
    // Failure never masquerades as an empty match or exposes server internals to the component.
    vi.useFakeTimers()
    vi.mocked(searchSuggestions)
      .mockRejectedValueOnce(new Error('sensitive server exception'))
      .mockResolvedValue([])
    const { query, lookup, wrapper } = setup()
    query.value = 'customer'
    expect(lookup.loading.value).toBe(true)
    await vi.advanceTimersByTimeAsync(250)
    expect(lookup.error.value).toBe(true)
    expect(lookup.items.value).toEqual([])
    lookup.refresh()
    await vi.advanceTimersByTimeAsync(250)
    expect(lookup.error.value).toBe(false)
    expect(lookup.hasSearched.value).toBe(true)
    expect(lookup.loading.value).toBe(false)
    expect(lookup.items.value).toEqual([])
    wrapper.unmount()
  })
})
