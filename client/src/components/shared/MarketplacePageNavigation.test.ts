import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import MarketplacePageNavigation from './MarketplacePageNavigation.vue'

const wrappers: ReturnType<typeof mount>[] = []
afterEach(() => {
  // Mounted navigation must not leave focus or controls behind for another workspace test.
  wrappers.splice(0).forEach((wrapper) => wrapper.unmount())
})

const items = [
  { id: 'overview-tab', label: 'Overview', panelId: 'overview-panel', count: 0 },
  { id: 'restricted-tab', label: 'Restricted', panelId: 'restricted-panel', disabled: true },
  { id: 'assets-tab', label: 'Assets', panelId: 'assets-panel', count: 12 },
]

describe('item-based marketplace navigation', () => {
  it('keeps business keys distinct from panel control IDs and preserves attention count names', async () => {
    // Task scopes use readable counts without repeating them in the accessible control name.
    const wrapper = mount(MarketplacePageNavigation, {
      props: {
        scope: 'page',
        mode: 'tabs',
        activeId: 'ownership',
        items: [
          {
            id: 'ownership',
            controlId: 'task-ownership-control',
            label: 'Ownership',
            ariaLabel: 'Ownership: 3 open actions',
            panelId: 'task-ownership-panel',
            count: 3,
            countTone: 'attention',
          },
        ],
      },
    })
    wrappers.push(wrapper)
    const tab = wrapper.get('#task-ownership-control')
    expect(tab.attributes('aria-label')).toBe('Ownership: 3 open actions')
    expect(tab.get('.marketplace-page-navigation__count').attributes('aria-hidden')).toBe('true')
    expect(tab.get('.marketplace-page-navigation__count').classes()).toContain(
      'marketplace-page-navigation__count--attention',
    )
    await tab.trigger('click')
    expect(wrapper.emitted('select')?.[0]?.[0]).toBe('ownership')
  })

  it('keeps section scroll actions as buttons without tab-panel semantics', async () => {
    // Business Rules scroll existing sections rather than replacing them with hidden tab panels.
    const wrapper = mount(MarketplacePageNavigation, {
      props: {
        scope: 'page',
        mode: 'sections',
        current: 'location',
        activeId: 'history',
        items: [{ id: 'history', label: 'History' }],
      },
    })
    wrappers.push(wrapper)
    const button = wrapper.get('button')
    expect(button.attributes('aria-current')).toBe('location')
    expect(button.attributes('role')).toBeUndefined()
    expect(wrapper.find('[role="tablist"]').exists()).toBe(false)
    await button.trigger('click')
    expect(wrapper.emitted('select')?.[0]?.[0]).toBe('history')
  })

  it('reveals accepted selections and responds to resize within the horizontal strip', async () => {
    // Bookmarked destinations stay visible without scrolling the document or its content panel.
    const wrapper = mount(MarketplacePageNavigation, {
      props: {
        scope: 'page',
        activeId: 'first',
        items: [
          { id: 'first', label: 'Overview', href: '#overview' },
          { id: 'last', label: 'Relationships', href: '#relationships' },
        ],
      },
    })
    wrappers.push(wrapper)
    const bar = wrapper.get('.marketplace-page-navigation').element as HTMLElement
    Object.defineProperties(bar, { clientWidth: { value: 100 }, scrollWidth: { value: 300 } })
    bar.getBoundingClientRect = () => new DOMRect(0, 0, 100, 48)
    const last = wrapper.get('#last').element as HTMLElement
    last.getBoundingClientRect = () => new DOMRect(200, 0, 80, 48)
    await wrapper.setProps({ activeId: 'last' })
    expect(bar.scrollLeft).toBe(180)
    last.getBoundingClientRect = () => new DOMRect(-20, 0, 80, 48)
    window.dispatchEvent(new Event('resize'))
    expect(bar.scrollLeft).toBe(160)
    await wrapper.setProps({ wrap: true, activeId: 'first' })
    expect(bar.scrollLeft).toBe(160)
  })
  it('preserves the slot contract, layout hooks and exposed scroll element', () => {
    // Existing pages keep their own markup and keyboard handling until explicitly migrated.
    const wrapper = mount(MarketplacePageNavigation, {
      props: { scope: 'section', as: 'div', wrap: true },
      attrs: { role: 'tablist', 'aria-label': 'Existing sections' },
      slots: { default: '<button role="tab" aria-selected="true">Overview</button>' },
    })
    wrappers.push(wrapper)
    expect(wrapper.get('.marketplace-page-navigation').element.tagName).toBe('DIV')
    expect(wrapper.get('.marketplace-page-navigation').attributes('role')).toBe('tablist')
    expect(wrapper.get('.marketplace-page-navigation').attributes('data-navigation-scope')).toBe(
      'section',
    )
    expect(wrapper.get('.marketplace-page-navigation').classes()).toContain(
      'marketplace-page-navigation--wrap',
    )
    expect(wrapper.findAll('button')).toHaveLength(1)
    expect(wrapper.vm.element).toBe(wrapper.get('.marketplace-page-navigation').element)
  })

  it('connects local tabs to page-owned panels and displays zero counts', async () => {
    // The page controls selection; badges communicate scope even when no records match.
    const wrapper = mount(MarketplacePageNavigation, {
      props: { scope: 'page', mode: 'tabs', items, activeId: 'overview-tab' },
      attrs: { 'aria-label': 'Asset sections' },
    })
    wrappers.push(wrapper)
    expect(wrapper.get('.marketplace-page-navigation').attributes('role')).toBe('tablist')
    expect(wrapper.get('.marketplace-page-navigation').attributes('aria-label')).toBe(
      'Asset sections',
    )
    expect(wrapper.get('#overview-tab').attributes()).toMatchObject({
      type: 'button',
      role: 'tab',
      'aria-selected': 'true',
      'aria-controls': 'overview-panel',
      tabindex: '0',
    })
    expect(wrapper.get('#overview-tab .marketplace-page-navigation__count').text()).toBe('0')
    expect(wrapper.get('#assets-tab').attributes('tabindex')).toBe('-1')
    await wrapper.get('#assets-tab').trigger('click')
    expect(wrapper.emitted('select')?.[0]?.[0]).toBe('assets-tab')
    expect(wrapper.get('#overview-tab').attributes('aria-selected')).toBe('true')
    await wrapper.setProps({ activeId: 'assets-tab' })
    expect(wrapper.get('#assets-tab').attributes('aria-selected')).toBe('true')
    expect(wrapper.get('#assets-tab').attributes('tabindex')).toBe('0')
    expect(wrapper.get('#overview-tab').attributes('tabindex')).toBe('-1')
  })

  it('shares arrow, Home and End activation while preserving browser shortcuts', async () => {
    // Keyboard users skip unavailable sections and selection flows through the page's normal action.
    const wrapper = mount(
      defineComponent({
        setup() {
          const activeId = ref('overview-tab')
          return () =>
            h(MarketplacePageNavigation, {
              scope: 'page',
              mode: 'tabs',
              items,
              activeId: activeId.value,
              onSelect: (id) => {
                activeId.value = id
              },
            })
        },
      }),
      { attachTo: document.body },
    )
    wrappers.push(wrapper)
    for (const [from, key, to] of [
      ['overview-tab', 'ArrowRight', 'assets-tab'],
      ['assets-tab', 'ArrowRight', 'overview-tab'],
      ['overview-tab', 'ArrowLeft', 'assets-tab'],
      ['assets-tab', 'Home', 'overview-tab'],
      ['overview-tab', 'End', 'assets-tab'],
    ]) {
      await wrapper.get(`#${from}`).trigger('keydown', { key })
      expect(document.activeElement?.id).toBe(to)
      expect(wrapper.get(`#${to}`).attributes('aria-selected')).toBe('true')
    }
    await wrapper.get('#assets-tab').trigger('keydown', { key: 'ArrowLeft', altKey: true })
    expect(wrapper.get('#assets-tab').attributes('aria-selected')).toBe('true')
  })

  it('keeps unavailable tabs out of activation and provides a fallback tab stop', async () => {
    // Removing permission for the current section leaves another available section reachable.
    const wrapper = mount(MarketplacePageNavigation, {
      props: { scope: 'page', mode: 'tabs', items, activeId: 'restricted-tab' },
    })
    wrappers.push(wrapper)
    expect(wrapper.get('#restricted-tab').attributes()).toMatchObject({
      disabled: '',
      'aria-disabled': 'true',
      tabindex: '-1',
    })
    await wrapper.get('#restricted-tab').trigger('click')
    expect(wrapper.emitted('select')).toBeUndefined()
    expect(wrapper.get('#overview-tab').attributes('tabindex')).toBe('0')
    await wrapper.setProps({ items: items.map((item) => ({ ...item, disabled: true })) })
    expect(wrapper.findAll('[tabindex="0"]')).toHaveLength(0)
    await wrapper.setProps({ items: [] })
    expect(wrapper.findAll('[role="tab"]')).toHaveLength(0)
  })

  it('renders native destinations and lets page guards prevent navigation', async () => {
    // Navigation keeps native href behavior while guarded pages can intercept the original event.
    const wrapper = mount(MarketplacePageNavigation, {
      props: {
        scope: 'main',
        activeId: 'quality-link',
        items: [
          { id: 'quality-link', label: 'Quality', href: '#data-quality', count: null },
          { id: 'checks-link', label: 'Checks', href: '#data-quality/checks' },
        ],
        onSelect: (_id, event) => event.preventDefault(),
      },
    })
    wrappers.push(wrapper)
    expect(wrapper.get('.marketplace-page-navigation').attributes('role')).toBeUndefined()
    expect(wrapper.get('#quality-link').attributes()).toMatchObject({
      href: '#data-quality',
      'aria-current': 'page',
    })
    expect(wrapper.get('#quality-link').attributes('aria-selected')).toBeUndefined()
    expect(wrapper.find('.marketplace-page-navigation__count').exists()).toBe(false)
    const event = new MouseEvent('click', { bubbles: true, cancelable: true })
    wrapper.get('#checks-link').element.dispatchEvent(event)
    expect(event.defaultPrevented).toBe(true)
    expect(wrapper.emitted('select')?.[0]).toEqual(['checks-link', event])
  })

  it('makes disabled destinations inert without exposing a navigable href', async () => {
    // A destination can remain visible to explain scope without offering an unavailable route.
    const wrapper = mount(MarketplacePageNavigation, {
      props: {
        scope: 'page',
        items: [{ id: 'admin-link', label: 'Admin', href: '#admin', disabled: true }],
      },
      slots: { label: '<strong>Admin section</strong>' },
    })
    wrappers.push(wrapper)
    const link = wrapper.get('#admin-link')
    expect(link.attributes()).toMatchObject({
      role: 'link',
      'aria-disabled': 'true',
      tabindex: '-1',
    })
    expect(link.attributes('href')).toBeUndefined()
    expect(link.get('strong').text()).toBe('Admin section')
    const event = new MouseEvent('click', { bubbles: true, cancelable: true })
    link.element.dispatchEvent(event)
    expect(event.defaultPrevented).toBe(true)
    expect(wrapper.emitted('select')).toBeUndefined()
  })
})
