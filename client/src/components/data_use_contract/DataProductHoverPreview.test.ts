import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { DataUseContractOverviewDataProduct } from '../../services/generated/data_use_contract_overview_data_product'
import { activeDataProductPreviewId } from './dataProductPreviewCoordinator'
import DataProductHoverPreview from './DataProductHoverPreview.vue'

enableAutoUnmount(afterEach)

const product: DataUseContractOverviewDataProduct = {
  id: 42,
  name: 'Application Portfolio Data Product',
  description:
    'Provides a consolidated view of all applications within the organisation, including key attributes such as ownership, lifecycle stage, business capability, and technology stack.',
  domain: { id: 1, name: 'Applications' },
  asset_overview: [
    { asset_type: 'database', label: 'Database', count: 2 },
    { asset_type: 'table', label: 'Table', count: 18 },
  ],
}

function setup(data = product, descriptionWordLimit?: number) {
  const wrapper = mount(DataProductHoverPreview, {
    attachTo: document.body,
    props: {
      product: data,
      ...(descriptionWordLimit === undefined ? {} : { descriptionWordLimit }),
    },
  })
  vi.spyOn(
    wrapper.get('.data-product-preview__trigger').element,
    'getBoundingClientRect',
  ).mockReturnValue(new DOMRect(300, 100, 160, 28))
  return wrapper
}

function triggerElement(wrapper: ReturnType<typeof setup>): HTMLAnchorElement | null {
  const element = wrapper.element.querySelector('.data-product-preview__trigger')
  return element instanceof HTMLAnchorElement ? element : null
}

afterEach(() => {
  vi.useRealTimers()
  activeDataProductPreviewId.value = null
})

describe('DataProductHoverPreview', () => {
  it('opens after the hover delay and stays open while the pointer enters the card', async () => {
    vi.useFakeTimers()
    const wrapper = setup()

    await wrapper.trigger('pointerenter', { pointerType: 'mouse' })
    await vi.advanceTimersByTimeAsync(249)
    expect(document.body.querySelector('[role="dialog"]')).toBeNull()
    await vi.advanceTimersByTimeAsync(1)
    await flushPromises()

    const panel = document.body.querySelector<HTMLElement>('[role="dialog"]')
    expect(panel?.getAttribute('aria-label')).toBe(`${product.name} preview`)
    const leaveForPanel = new Event('pointerleave')
    Object.defineProperty(leaveForPanel, 'relatedTarget', { value: panel })
    wrapper.element.dispatchEvent(leaveForPanel)
    panel?.dispatchEvent(new Event('pointerenter'))
    await vi.advanceTimersByTimeAsync(150)
    expect(document.body.querySelector('[role="dialog"]')).not.toBeNull()

    const leavePanel = new Event('pointerleave')
    Object.defineProperty(leavePanel, 'relatedTarget', { value: document.body })
    panel?.dispatchEvent(leavePanel)
    await vi.advanceTimersByTimeAsync(150)
    expect(document.body.querySelector('[role="dialog"]')).toBeNull()
  })

  it('shows the word-capped description, asset counts, and canonical details link', async () => {
    const wrapper = setup(product, 5)
    triggerElement(wrapper)?.focus()
    await flushPromises()

    const panel = document.body.querySelector<HTMLElement>('[role="dialog"]')
    expect(panel?.textContent).toContain('Provides a consolidated view of…')
    expect(panel?.textContent).toContain('Overview assets')
    expect(panel?.textContent).toContain('Tables')
    expect(panel?.textContent).toContain('18')
    expect(panel?.querySelector('a[href="#products/42"]')?.textContent).toContain(
      'View data product',
    )
  })

  it('keeps the above-placement arrow outside the scrollable content', async () => {
    const wrapper = setup({
      ...product,
      asset_overview: [{ asset_type: 'table', label: 'Table', count: 18 }],
    })
    vi.spyOn(
      wrapper.get('.data-product-preview__trigger').element,
      'getBoundingClientRect',
    ).mockReturnValue(new DOMRect(300, window.innerHeight - 40, 160, 28))
    const bounds = vi
      .spyOn(HTMLElement.prototype, 'getBoundingClientRect')
      .mockReturnValue(new DOMRect(0, 0, 360, 260))

    try {
      triggerElement(wrapper)?.focus()
      await flushPromises()

      const panel = document.body.querySelector<HTMLElement>('[role="dialog"]')
      expect(panel?.classList.contains('data-product-preview__panel--above')).toBe(true)
      const content = panel?.querySelector('.data-product-preview__content')
      const arrow = panel?.querySelector('.data-product-preview__arrow')
      expect(content?.querySelector('.product-assets__row')).not.toBeNull()
      expect(arrow?.parentElement).toBe(panel)
      expect(content?.contains(arrow ?? null)).toBe(false)
    } finally {
      bounds.mockRestore()
    }
  })

  it('opens on keyboard focus, closes on Escape, and does not reopen when restoring focus', async () => {
    const wrapper = setup()
    const trigger = triggerElement(wrapper)
    trigger?.focus()
    await flushPromises()
    expect(document.body.querySelector('[role="dialog"]')).not.toBeNull()

    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await flushPromises()
    expect(document.body.querySelector('[role="dialog"]')).toBeNull()
    expect(document.activeElement).toBe(trigger)
  })

  it('shows a missing-description fallback and supports the close control', async () => {
    const wrapper = setup({ ...product, description: '' })
    triggerElement(wrapper)?.focus()
    await flushPromises()
    const panel = document.body.querySelector<HTMLElement>('[role="dialog"]')
    expect(panel?.textContent).toContain('No description available.')

    panel?.querySelector<HTMLButtonElement>('[aria-label="Close data product preview"]')?.click()
    await flushPromises()
    expect(document.body.querySelector('[role="dialog"]')).toBeNull()
  })

  it('lets touch open the card and exposes a semantic details link', async () => {
    const wrapper = setup()
    const trigger = wrapper.get('.data-product-preview__trigger')
    await trigger.trigger('pointerdown', { pointerType: 'touch' })
    const click = new MouseEvent('click', { bubbles: true, cancelable: true })
    trigger.element.dispatchEvent(click)
    await flushPromises()

    expect(click.defaultPrevented).toBe(true)
    expect(document.body.querySelector('[role="dialog"]')).not.toBeNull()
    expect(
      document.body.querySelector('[role="dialog"] a[href="#products/42"]')?.textContent,
    ).toContain('View data product')
  })

  it('closes another product preview when a different chip receives focus', async () => {
    const first = setup()
    const second = setup({ ...product, id: 43, name: 'Second Product' })
    triggerElement(first)?.focus()
    await flushPromises()
    triggerElement(second)?.focus()
    await flushPromises()

    const panels = document.body.querySelectorAll('[role="dialog"]')
    expect(panels).toHaveLength(1)
    expect(panels[0]?.getAttribute('aria-label')).toBe('Second Product preview')
  })
})
