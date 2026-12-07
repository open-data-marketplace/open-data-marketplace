import { enableAutoUnmount, mount } from '@vue/test-utils'
import { defineComponent } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useRetryableSearch } from './useRetryableSearch'

enableAutoUnmount(afterEach)
beforeEach(() => vi.useFakeTimers())
afterEach(() => vi.useRealTimers())
function deferred<T>() {
  // Control response order independently from typing and timeout clocks.
  let resolve!: (value: T) => void, reject!: (error: Error) => void
  const promise = new Promise<T>((yes, no) => {
    resolve = yes
    reject = no
  })
  return { promise, resolve, reject }
}
function search<Input, Result>(loader: (input: Input, signal: AbortSignal) => Promise<Result>) {
  // Exercise the same component lifetime that releases requests when a picker is closed or removed.
  let state!: ReturnType<typeof useRetryableSearch<Input, Result>>
  const wrapper = mount(
    defineComponent({
      setup() {
        state = useRetryableSearch(loader, { timeoutMs: 1000 })
        return () => null
      },
    }),
  )
  return { state, wrapper }
}
describe('recoverable picker searches', () => {
  it('retries the exact query/context, distinguishes empty success and never retries automatically', async () => {
    // Failure does not erase meaningful criteria or turn an unavailable directory into an empty result.
    const loader = vi
      .fn()
      .mockRejectedValueOnce(new Error('503'))
      .mockRejectedValueOnce(new TypeError('Network'))
      .mockResolvedValueOnce([])
    const { state } = search(loader)
    const criteria = { query: 'Zoë & 李', glossary: 7, scope: 'context' }
    state.run(criteria)
    await vi.advanceTimersByTimeAsync(0)
    expect(state.error.value).toBe(true)
    expect(state.result.value).toBeUndefined()
    state.retry()
    expect(state.loading.value).toBe(true)
    expect(state.retrying.value).toBe(true)
    await vi.advanceTimersByTimeAsync(0)
    expect(state.error.value).toBe(true)
    state.retry()
    await vi.advanceTimersByTimeAsync(0)
    expect(state.error.value).toBe(false)
    expect(state.result.value).toEqual([])
    expect(state.hasSearched.value).toBe(true)
    expect(loader.mock.calls.map(([input]) => input)).toEqual([criteria, criteria, criteria])
    await vi.advanceTimersByTimeAsync(5000)
    expect(loader).toHaveBeenCalledTimes(3)
  })
  it('coalesces repeated retries and rejects superseded responses and errors', async () => {
    // Only the newest user intent may publish options, even when a loader ignores abort.
    const old = deferred<string[]>(),
      latest = deferred<string[]>()
    const loader = vi
      .fn()
      .mockRejectedValueOnce(new Error('Failed'))
      .mockReturnValueOnce(old.promise)
      .mockReturnValueOnce(latest.promise)
    const { state } = search<string, string[]>(loader)
    state.run('old')
    await vi.advanceTimersByTimeAsync(0)
    state.retry()
    state.retry()
    state.retry()
    expect(loader).toHaveBeenCalledTimes(2)
    state.run('new')
    expect(loader.mock.calls[1]?.[1].aborted).toBe(true)
    latest.resolve(['new'])
    await vi.advanceTimersByTimeAsync(0)
    old.reject(new Error('Late failure'))
    await vi.advanceTimersByTimeAsync(0)
    expect(state.result.value).toEqual(['new'])
    expect(state.error.value).toBe(false)
  })
  it('debounces typing and cancels delayed work before it starts', async () => {
    // Multiple keystrokes produce one lookup rather than a request storm.
    const loader = vi.fn(async (query: string) => [query])
    const { state } = search(loader)
    state.run('a', 200)
    state.run('ab', 200)
    await vi.advanceTimersByTimeAsync(200)
    expect(loader).toHaveBeenCalledTimes(1)
    expect(state.result.value).toEqual(['ab'])
    state.run('cancelled', 200)
    state.cancel()
    await vi.advanceTimersByTimeAsync(200)
    expect(loader).toHaveBeenCalledTimes(1)
  })
  it('turns a stalled request into a retryable timeout and ignores its late result', async () => {
    // Timeout recovery also works for older callbacks that fail to observe the provided AbortSignal.
    const slow = deferred<string[]>()
    const loader = vi.fn().mockReturnValueOnce(slow.promise).mockResolvedValueOnce(['Recovered'])
    const { state } = search<string, string[]>(loader)
    state.run('same')
    await vi.advanceTimersByTimeAsync(1000)
    expect(state.error.value).toBe(true)
    expect(state.loading.value).toBe(false)
    expect(loader.mock.calls[0]?.[1].aborted).toBe(true)
    state.retry()
    await vi.advanceTimersByTimeAsync(0)
    slow.resolve(['Stale'])
    await vi.advanceTimersByTimeAsync(0)
    expect(state.result.value).toEqual(['Recovered'])
  })
  it('releases requests and timers on selection or unmount', async () => {
    // Cancelled searches cannot repopulate a closed picker or show a spurious error.
    const pending = deferred<string[]>()
    const loader = vi.fn((_query: string, _signal: AbortSignal) => pending.promise)
    const { state, wrapper } = search(loader)
    state.run('query')
    state.reset()
    expect(state.hasSearched.value).toBe(false)
    expect(loader.mock.calls[0]?.[1].aborted).toBe(true)
    wrapper.unmount()
    pending.resolve(['Late'])
    await vi.advanceTimersByTimeAsync(0)
    expect(state.result.value).toBeUndefined()
    expect(state.error.value).toBe(false)
    expect(vi.getTimerCount()).toBe(0)
  })
})
