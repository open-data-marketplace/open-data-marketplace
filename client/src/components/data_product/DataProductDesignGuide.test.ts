import { enableAutoUnmount, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DataProductDesignGuide from './DataProductDesignGuide.vue'

enableAutoUnmount(afterEach)
let previousHeader = ''
let previousGutter = ''
beforeEach(() => {
  // Use the same shared header and gutter values when testing whether the complete guidance fits.
  const root = document.documentElement.style
  previousHeader = root.getPropertyValue('--app-header-height')
  previousGutter = root.getPropertyValue('--space-4')
  root.setProperty('--app-header-height', '68px')
  root.setProperty('--space-4', '16px')
})
afterEach(() => {
  // Restore browser geometry and tokens so unrelated editors keep their own layout assumptions.
  document.documentElement.style.setProperty('--app-header-height', previousHeader)
  document.documentElement.style.setProperty('--space-4', previousGutter)
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('Permanent Data Product design guidance', () => {
  it('shows four core principles and keeps the remaining six in a disclosure', () => {
    // Authors can read the essentials immediately and expand the rest on demand.
    const wrapper = mount(DataProductDesignGuide)
    expect(wrapper.get('h2').text()).toBe('Design guidance')
    expect(wrapper.findAll('section > ul > li')).toHaveLength(4)
    expect(wrapper.get('summary').text()).toBe('More design guidance')
    const disclosure = wrapper.get('details')
    expect(disclosure.element.open).toBe(false)
    expect(disclosure.findAll('li')).toHaveLength(6)
    expect(disclosure.text()).toContain('manage breaking changes.')
    expect(wrapper.text()).toContain('lineage, data quality, security')
  })

  it('only allows pinning when the complete card fits and rechecks resized content and viewports', () => {
    // Long copy or a shorter screen must release the sidebar so every principle stays reachable.
    let height = 620
    let resize = () => {}
    const disconnect = vi.fn()
    const observe = vi.fn()
    vi.stubGlobal('innerHeight', 900)
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(
      () => new DOMRect(0, 0, 420, height),
    )
    vi.stubGlobal(
      'ResizeObserver',
      class {
        constructor(callback: () => void) {
          resize = callback
        }
        observe = observe
        disconnect = disconnect
      },
    )
    const wrapper = mount(DataProductDesignGuide)
    expect(observe).toHaveBeenCalledWith(wrapper.element)
    expect(wrapper.emitted('fitChange')?.slice(-1)[0]).toEqual([true])
    height = 850
    resize()
    expect(wrapper.emitted('fitChange')?.slice(-1)[0]).toEqual([false])
    vi.stubGlobal('innerHeight', 1000)
    window.dispatchEvent(new Event('resize'))
    expect(wrapper.emitted('fitChange')?.slice(-1)[0]).toEqual([true])
    wrapper.unmount()
    expect(disconnect).toHaveBeenCalledOnce()
  })
})
