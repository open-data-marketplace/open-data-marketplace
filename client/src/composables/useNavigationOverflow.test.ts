import { mount } from '@vue/test-utils'
import { defineComponent, h, nextTick, ref } from 'vue'
import { describe, expect, it, vi } from 'vitest'
import { navigationVisibleCount, useNavigationOverflow } from './useNavigationOverflow'

describe('measured Marketplace navigation partition', () => {
  it('does not reserve More when every destination fits', () => {
    expect(navigationVisibleCount([80, 120, 100], 322, 70, 10)).toBe(3)
    expect(navigationVisibleCount([80], 82, 70, 10)).toBe(1)
    expect(navigationVisibleCount([], 0, 70, 10)).toBe(0)
  })

  it('reserves the trigger, all gaps and a fractional safety margin', () => {
    expect(navigationVisibleCount([80, 120, 100], 321, 70, 10)).toBe(2)
    expect(navigationVisibleCount([80.5, 120.25, 100], 292.74, 70, 10)).toBe(1)
    expect(navigationVisibleCount([80.5, 120.25, 100], 292.75, 70, 10)).toBe(2)
  })
  it('reserves More for fixed dropdown destinations even when candidates otherwise fit', () => {
    expect(navigationVisibleCount([80, 120], 222, 70, 10, true)).toBe(1)
    expect(navigationVisibleCount([80, 120], 292, 70, 10, true)).toBe(2)
  })

  it('does not skip a long label to display a later shorter destination', () => {
    expect(navigationVisibleCount([80, 300, 20], 250, 70, 10)).toBe(1)
    expect(navigationVisibleCount([300], 100, 70, 10)).toBe(0)
    expect(navigationVisibleCount([80, 100], 50, 70, 10)).toBe(0)
  })

  it('repartitions added, removed and translated destinations without stored widths', () => {
    expect(navigationVisibleCount([80], 250, 70, 10)).toBe(1)
    expect(navigationVisibleCount([80, 100, 100], 250, 70, 10)).toBe(1)
    expect(navigationVisibleCount([280, 100], 250, 70, 10)).toBe(0)
    expect(navigationVisibleCount([80, 100], 250, 70, 10)).toBe(2)
  })

  it('remeasures reactive configuration and container changes, batches reads and disconnects', async () => {
    let resize: ResizeObserverCallback = () => {}
    const disconnect = vi.fn()
    const observer = { observe: vi.fn(), unobserve: vi.fn(), disconnect }
    vi.stubGlobal(
      'ResizeObserver',
      class {
        constructor(callback: ResizeObserverCallback) {
          resize = callback
        }
        observe = observer.observe
        unobserve = observer.unobserve
        disconnect = disconnect
      },
    )
    let callback: FrameRequestCallback | undefined
    const request = vi.fn((next: FrameRequestCallback) => {
      callback = next
      return 1
    })
    vi.stubGlobal('requestAnimationFrame', request)
    vi.stubGlobal('cancelAnimationFrame', vi.fn())
    let available = 400
    const widths = ref([60, 100, 170])
    const bounds = vi
      .spyOn(HTMLElement.prototype, 'getBoundingClientRect')
      .mockImplementation(function (this: HTMLElement) {
        const width = this.hasAttribute('data-measure-item')
          ? Number(this.textContent)
          : this.hasAttribute('data-measure-more')
            ? 70
            : available
        return new DOMRect(0, 0, width, 32)
      })
    const Harness = defineComponent({
      setup() {
        const container = ref<HTMLElement | null>(null)
        const measurements = ref<HTMLElement | null>(null)
        const state = useNavigationOverflow(container, measurements, () => widths.value)
        return { ...state, container, measurements }
      },
      render() {
        return h('nav', { ref: 'container', style: { display: 'flex', columnGap: '10px' } }, [
          h('div', { ref: 'measurements' }, [
            ...widths.value.map((width) => h('span', { 'data-measure-item': '' }, width)),
            h('span', { 'data-measure-more': '' }, 'More'),
          ]),
        ])
      },
    })
    const wrapper = mount(Harness)
    async function paint() {
      await nextTick()
      callback?.(0)
      await nextTick()
      await nextTick()
    }
    try {
      await paint()
      expect(wrapper.vm.visibleCount).toBe(3)
      expect(wrapper.vm.ready).toBe(true)
      widths.value.push(120)
      await paint()
      expect(wrapper.vm.visibleCount).toBe(2)
      widths.value[0] = 350
      await paint()
      expect(wrapper.vm.visibleCount).toBe(0)
      widths.value = [120]
      await paint()
      expect(wrapper.vm.visibleCount).toBe(1)
      available = 100
      const previousRequests = request.mock.calls.length
      resize([], observer)
      resize([], observer)
      expect(request.mock.calls.length).toBe(previousRequests + 1)
      await paint()
      expect(wrapper.vm.visibleCount).toBe(0)
      available = 400
      resize([], observer)
      await paint()
      expect(wrapper.vm.visibleCount).toBe(1)
    } finally {
      wrapper.unmount()
      bounds.mockRestore()
      vi.unstubAllGlobals()
    }
    expect(disconnect).toHaveBeenCalledOnce()
  })
})
