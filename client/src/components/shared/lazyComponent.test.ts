import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import RouteLoadingState from './RouteLoadingState.vue'
import { createLazyRouteComponent, lazyComponent } from './lazyComponent'

const page = defineComponent({ template: '<h1>Catalogue page</h1>' })
const lazyRouteComponent = createLazyRouteComponent(RouteLoadingState)
afterEach(() => vi.useRealTimers())

describe('deferred catalogue content', () => {
  it('downloads content only when mounted and announces slow downloads', async () => {
    // Loading another page must not add its download to the initial catalogue request.
    vi.useFakeTimers()
    let finish!: (value: typeof page) => void
    const loader = vi.fn(
      () =>
        new Promise<typeof page>((resolve) => {
          finish = resolve
        }),
    )
    const DeferredPage = lazyComponent(loader)
    expect(loader).not.toHaveBeenCalled()
    const wrapper = mount(
      defineComponent({ components: { DeferredPage }, template: '<DeferredPage />' }),
    )
    await vi.advanceTimersByTimeAsync(150)
    expect(wrapper.get('[role="status"]').text()).toContain('Loading content')
    finish(page)
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Catalogue page')
    wrapper.unmount()
  })

  it('offers an explicit reload after a failed module download', async () => {
    // Browser module caches require a reload; the visitor decides when to discard unsaved changes.
    vi.useFakeTimers()
    const reload = vi.fn()
    vi.stubGlobal('location', { reload })
    const loader = vi.fn().mockRejectedValue(new Error('offline'))
    const DeferredPage = lazyComponent(loader)
    const wrapper = mount(
      defineComponent({ components: { DeferredPage }, template: '<DeferredPage />' }),
    )
    await vi.advanceTimersByTimeAsync(150)
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('could not be loaded')
    expect(wrapper.text()).toContain('Unsaved changes will be lost')
    expect(reload).not.toHaveBeenCalled()
    await wrapper.get('button').trigger('click')
    expect(reload).toHaveBeenCalledOnce()
    wrapper.unmount()
    vi.unstubAllGlobals()
  })

  it('shows the full transition only after a route has remained pending', async () => {
    // Slow route bundles get a stable transition while fast navigation stays free of flashes.
    vi.useFakeTimers()
    let finish!: (value: typeof page) => void
    const RoutePage = lazyRouteComponent(
      () =>
        new Promise<typeof page>((resolve) => {
          finish = resolve
        }),
    )
    const wrapper = mount(defineComponent({ components: { RoutePage }, template: '<RoutePage />' }))

    await vi.advanceTimersByTimeAsync(199)
    expect(wrapper.find('.route-loading').exists()).toBe(false)
    await vi.advanceTimersByTimeAsync(1)
    expect(wrapper.get('.route-loading h1').text()).toBe('Loading your content')
    expect(wrapper.get('[role="progressbar"]').attributes('aria-valuenow')).toBeUndefined()
    expect(wrapper.text()).not.toContain('Loading content')

    finish(page)
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Catalogue page')
    wrapper.unmount()
  })

  it('keeps fast route changes free of a loading flash', async () => {
    vi.useFakeTimers()
    const RoutePage = lazyRouteComponent(vi.fn().mockResolvedValue(page))
    const wrapper = mount(defineComponent({ components: { RoutePage }, template: '<RoutePage />' }))

    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Catalogue page')
    expect(wrapper.find('.route-loading').exists()).toBe(false)
    wrapper.unmount()
  })

  it('keeps a route bundle failure recoverable', async () => {
    vi.useFakeTimers()
    const reload = vi.fn()
    vi.stubGlobal('location', { reload })
    const RoutePage = lazyRouteComponent(vi.fn().mockRejectedValue(new Error('offline')))
    const wrapper = mount(defineComponent({ components: { RoutePage }, template: '<RoutePage />' }))

    await vi.advanceTimersByTimeAsync(200)
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('could not be loaded')
    await wrapper.get('button').trigger('click')
    expect(reload).toHaveBeenCalledOnce()

    wrapper.unmount()
    vi.unstubAllGlobals()
  })
})
