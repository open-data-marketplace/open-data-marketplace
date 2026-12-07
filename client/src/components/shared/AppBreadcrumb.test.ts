import { mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import AppBreadcrumb from './AppBreadcrumb.vue'
import { assetBreadcrumbs } from '../asset/assetBreadcrumbs'
import { resolveBreadcrumbs, breadcrumbHref } from './breadcrumbRoutes'

describe('Unified Marketplace breadcrumb', () => {
  it.each([1440, 350])(
    'shows Asset icons and omits the Source system at %i pixels',
    async (width) => {
      // The Source stays in the hierarchy card; only physical Asset levels enter breadcrumb overflow.
      const geometry = vi
        .spyOn(HTMLElement.prototype, 'getBoundingClientRect')
        .mockReturnValue(new DOMRect(0, 0, width, 60))
      const types = ['source_system', 'catalog', 'database', 'schema', 'table', 'column']
      const wrapper = mount(AppBreadcrumb, {
        attachTo: document.body,
        attrs: { style: 'font-size: 13px' },
        props: {
          hierarchy: true,
          items: assetBreadcrumbs(
            types.map((type, index) => ({ id: index + 1, type, label: type, name: type })),
          ),
        },
      })
      await wrapper.vm.$nextTick()
      expect(wrapper.findAll('a, [aria-current="page"]').map((item) => item.text())).not.toContain(
        'source_system',
      )
      for (const type of types.filter((kind) => kind !== 'source_system')) {
        const level = wrapper
          .findAll('a, [aria-current="page"]')
          .find((item) => item.text() === type)
        expect(level?.get('.entity-icon').attributes('data-entity-icon')).toBe(type)
        expect(level?.get('.entity-icon').attributes('aria-hidden')).toBe('true')
      }
      if (width === 350)
        expect(wrapper.get('.app-breadcrumb__menu').findAll('.entity-icon')).toHaveLength(3)
      wrapper.unmount()
      geometry.mockRestore()
    },
  )
  it('keeps both application links usable while a physical path is loading', () => {
    // A pending Asset read supplies context without an invented current Asset or an active-page marker.
    const wrapper = mount(AppBreadcrumb, {
      props: {
        hierarchy: true,
        items: [
          { label: 'Home', href: '#discover' },
          { label: 'Data assets', href: '#assets' },
        ],
      },
    })
    expect(wrapper.findAll('a').map((link) => link.attributes('href'))).toEqual([
      '#discover',
      '#assets',
    ])
    expect(wrapper.find('[aria-current="page"]').exists()).toBe(false)
    wrapper.unmount()
  })

  it.each([1440, 960, 350])(
    'preserves physical context within %i available pixels',
    async (width) => {
      // Asset-only overflow retains the nearest parent/current and exposes every omitted ancestor in order.
      const geometry = vi
        .spyOn(HTMLElement.prototype, 'getBoundingClientRect')
        .mockReturnValue(new DOMRect(0, 0, width, 60))
      const labels = [
        'Home',
        'Data assets',
        'Platform',
        'Catalog',
        'Database',
        'Schema',
        'Table',
        'Column',
      ]
      const wrapper = mount(AppBreadcrumb, {
        attachTo: document.body,
        attrs: { style: 'font-size: 13px' },
        props: {
          hierarchy: true,
          items: labels.map((label, index) => ({
            label,
            href: index === 7 ? undefined : `#assets/${index}`,
            current: index === 7,
          })),
          homeTo: '#assets/0',
        },
      })
      await wrapper.vm.$nextTick()
      const visible = wrapper
        .findAll('.app-breadcrumb__item .app-breadcrumb__label')
        .map((item) => item.text())
      expect(visible).toEqual(
        width === 1440
          ? labels
          : width === 960
            ? ['Home', 'Data assets', 'Platform', 'Table', 'Column']
            : ['Home', 'Data assets', 'Table', 'Column'],
      )
      expect(wrapper.get('[aria-current="page"]').element.tagName).toBe('SPAN')
      if (width < 1440) {
        expect(wrapper.findAll('.app-breadcrumb__menu a').map((item) => item.text())).toEqual(
          width === 960
            ? ['Catalog', 'Database', 'Schema']
            : ['Platform', 'Catalog', 'Database', 'Schema'],
        )
        const details = wrapper.get('details')
        ;(details.element as HTMLDetailsElement).open = true
        await details.trigger('keydown', { key: 'Escape' })
        expect((details.element as HTMLDetailsElement).open).toBe(false)
      }
      wrapper.unmount()
      geometry.mockRestore()
    },
  )

  it('resolves static catalogue labels and never links the current page', () => {
    // Collection identity uses the dispatcher registry, including a real Home destination.
    const wrapper = mount(AppBreadcrumb, { props: { route: 'products' } })
    expect(wrapper.get('nav').attributes('aria-label')).toBe('Breadcrumb')
    expect(wrapper.get('a').attributes('href')).toBe('#discover')
    expect(wrapper.get('[aria-current="page"]').text()).toBe('Data products')
    expect(wrapper.get('[aria-current="page"]').element.tagName).toBe('SPAN')
    expect(resolveBreadcrumbs('missing-route')).toEqual([])
    expect(breadcrumbHref('/products/1?tab=assets')).toBe('#products/1?tab=assets')
  })
  it('preserves dynamic identity, explicit Home and route identifiers', async () => {
    // Detail labels update from page data without another request or a second Home item.
    const wrapper = mount(AppBreadcrumb, {
      props: {
        items: [
          { label: 'Home', href: '#discover' },
          { label: 'Products', to: '/products' },
          { label: 'Customer Profile', to: '/products/1' },
        ],
      },
    })
    expect(wrapper.findAll('.app-breadcrumb__home')).toHaveLength(1)
    expect(wrapper.findAll('a').map((a) => a.attributes('href'))).toEqual([
      '#discover',
      '#products',
    ])
    await wrapper.setProps({
      items: [{ label: 'Products', to: '/products' }, { label: 'Changed name' }],
    })
    expect(wrapper.get('[aria-current="page"]').text()).toBe('Changed name')
    expect(wrapper.get('[aria-current="page"]').attributes('title')).toBe('Changed name')
  })
  it('does not mistake a first category icon for Home when Home is disabled', () => {
    // Embedding a partial trail must not imply a home destination.
    const wrapper = mount(AppBreadcrumb, {
      props: {
        showHome: false,
        items: [
          { label: 'Products', to: '#products', icon: 'database' },
          { label: 'Detail', current: true },
        ],
      },
    })
    expect(wrapper.find('.app-breadcrumb__home').exists()).toBe(false)
    expect(wrapper.find('.icon').exists()).toBe(true)
  })
  it('exposes deep ancestors through a keyboard-dismissible disclosure', async () => {
    // Narrow screens collapse ancestors without deleting their accessible navigation names.
    const wrapper = mount(AppBreadcrumb, {
      props: {
        items: [
          { label: 'Glossaries', to: '#glossary' },
          { label: 'Workforce', to: '#glossary/32' },
          { label: 'Employee', to: '#business-terms/242' },
          { label: 'Edit' },
        ],
      },
    })
    expect(wrapper.classes()).toContain('app-breadcrumb--deep')
    const details = wrapper.get('details')
    ;(details.element as HTMLDetailsElement).open = true
    await details.trigger('keydown', { key: 'Escape' })
    expect((details.element as HTMLDetailsElement).open).toBe(false)
    expect(wrapper.get('summary').attributes('aria-label')).toBe('Show 3 hidden ancestors')
    expect(wrapper.get('.app-breadcrumb__menu').text()).toContain('Workforce')
  })
  it('lets inline editors handle their existing same-route Cancel transition', async () => {
    // The presentational link exposes activation without taking ownership of the route or form state.
    const wrapper = mount(AppBreadcrumb, {
      props: { items: [{ label: 'Products', to: '#products' }, { label: 'Create' }] },
    })
    await wrapper.get('a[href="#products"]').trigger('click')
    expect(wrapper.emitted('navigate')?.[0]?.[0]).toBe('#products')
  })

  it.each(['Loading data asset…', 'Data asset not found'])(
    'keeps safe ancestor navigation during %s',
    (label) => {
      // Pending/missing data uses page-provided labels and no fabricated detail URL.
      const wrapper = mount(AppBreadcrumb, {
        props: { items: [{ label: 'Data assets', to: '#assets' }, { label }] },
      })
      expect(wrapper.get('[aria-current="page"]').text()).toBe(label)
      expect(wrapper.findAll('a').map((a) => a.attributes('href'))).toEqual([
        '#discover',
        '#assets',
      ])
    },
  )
})
