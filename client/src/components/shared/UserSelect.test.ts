import { DOMWrapper, enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import UserSelect from './UserSelect.vue'
import { flushAsyncViews } from '../../testUtils'

enableAutoUnmount(afterEach)
afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
})
const retained = { value: 149, label: 'Retained Owner' }
const later = { id: 2000, display_name: 'Zelda Owner', email: 'zelda@example.test' }

function owners(items: (typeof later)[]) {
  // These are the exact bounded search fields returned by FastAPI, without full User profiles.
  return Response.json({ items, total: items.length })
}

function control() {
  // A historical owner outside the initial result window stays visible without becoming a new choice.
  return mount(UserSelect, {
    props: { id: 'owner', label: 'Owner', modelValue: 149, options: [retained] },
    attachTo: document.body,
  })
}

describe('UserSelect', () => {
  it('searches beyond the first page and preserves the selected owner until a replacement is chosen', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    const fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = new URL(String(input), 'http://localhost')
      expect(url.pathname).toBe('/api/users/search')
      expect(url.searchParams.get('limit')).toBe('20')
      expect(url.searchParams.get('active')).toBe('true')
      return owners(
        url.searchParams.get('search')
          ? [later]
          : Array.from({ length: 20 }, (_, index) => ({
              id: index + 1,
              display_name: `Owner ${index + 1}`,
              email: '',
            })),
      )
    })
    vi.stubGlobal('fetch', fetch)
    const wrapper = control()
    expect(wrapper.get('#owner').text()).toContain('Retained Owner')
    expect(fetch).not.toHaveBeenCalled()
    await wrapper.get('#owner').trigger('click')
    await flushPromises()
    expect(document.querySelectorAll('[role="option"]')).toHaveLength(20)
    await new DOMWrapper(document.querySelector<HTMLInputElement>('#owner-search')).setValue(
      'Zelda',
    )
    await vi.advanceTimersByTimeAsync(200)
    await flushPromises()
    expect(wrapper.get('#owner').text()).toContain('Retained Owner')
    await new DOMWrapper(document.querySelector<HTMLInputElement>('#owner-search')).trigger(
      'keydown',
      { key: 'Enter' },
    )
    expect(wrapper.emitted('update:modelValue')).toEqual([[2000]])
    await wrapper.setProps({
      modelValue: 2000,
      options: [retained, { value: 2000, label: 'User 2000' }],
    })
    expect(wrapper.get('#owner').text()).toContain('Zelda Owner')
  })

  it('discards stale searches and reports empty, failure and retry states', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    let resolveOld!: (response: Response) => void
    const fetch = vi.fn((input: RequestInfo | URL) => {
      const query = new URL(String(input), 'http://localhost').searchParams.get('search')
      if (!query)
        return new Promise<Response>((resolve) => {
          resolveOld = resolve
        })
      return Promise.resolve(
        query === 'missing'
          ? owners([])
          : query === 'fail'
            ? Response.json({ detail: 'Unavailable' }, { status: 503 })
            : owners([later]),
      )
    })
    vi.stubGlobal('fetch', fetch)
    const wrapper = control()
    await wrapper.get('#owner').trigger('click')
    expect(document.body.textContent).toContain('Searching…')
    await new DOMWrapper(document.querySelector<HTMLInputElement>('#owner-search')).setValue(
      'Zelda',
    )
    await vi.advanceTimersByTimeAsync(200)
    await flushPromises()
    resolveOld(owners([{ id: 1, display_name: 'Outdated owner', email: '' }]))
    await flushPromises()
    expect(document.body.textContent).not.toContain('Outdated owner')
    expect(document.body.textContent).toContain('Zelda Owner')
    for (const [query, text] of [
      ['missing', 'No options found'],
      ['fail', 'Options could not be loaded'],
      ['retry', 'Zelda Owner'],
    ]) {
      await new DOMWrapper(document.querySelector<HTMLInputElement>('#owner-search')).setValue(
        query,
      )
      await vi.advanceTimersByTimeAsync(200)
      await flushAsyncViews()
      expect(document.body.textContent).toContain(text)
    }
    expect(wrapper.get('#owner').text()).toContain('Retained Owner')
  })
})
