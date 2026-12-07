import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import MarketplacePageComposition from './MarketplacePageComposition.vue'
import MarketplacePageHeader from './MarketplacePageHeader.vue'
import MarketplacePageNavigation from './MarketplacePageNavigation.vue'
import AppBreadcrumb from './AppBreadcrumb.vue'

describe('Marketplace upper-page composition contracts', () => {
  it.each(['page', 'main', 'section'] as const)(
    'places %s navigation in its explicit content scope',
    (scope) => {
      // A persistent contextual rail stays outside main/section navigation, while page tabs precede both tracks.
      const wrapper = mount(MarketplacePageComposition, {
        props: { pattern: 'entity', navigationScope: scope },
        slots: {
          hero: '<h1>Customer</h1>',
          navigation: '<nav data-test="navigation">Overview</nav>',
          default: '<p>Definition</p>',
          sidebar: '<p>Ownership</p>',
        },
      })
      const grid = wrapper.find('.marketplace-detail-layout')
      expect(grid.find('[data-test="navigation"]').exists()).toBe(scope !== 'page')
      expect(wrapper.find('aside').text()).toBe('Ownership')
      expect(
        wrapper.find('.marketplace-page-composition').attributes('data-navigation-scope'),
      ).toBe(scope)
    },
  )

  it('keeps integrated hierarchy inside the banner without duplicating breadcrumbs', () => {
    // Branded browsing owns the background; framed detail places the same hierarchy outside its hero.
    const wrapper = mount(MarketplacePageComposition, {
      props: { pattern: 'branded', breadcrumbs: 'integrated' },
      slots: { breadcrumbs: '<nav>Home / Workforce</nav>', hero: '<h1>Workforce</h1>' },
    })
    expect(wrapper.findAll('nav')).toHaveLength(1)
    expect(wrapper.find('.marketplace-page-composition__hero nav').exists()).toBe(true)
  })

  it('retains identity, metadata, branding and permission-owned actions in the shared header', () => {
    // The structural component does not create actions or fetch entity information itself.
    const wrapper = mount(MarketplacePageHeader, {
      props: {
        title: 'Employee',
        eyebrow: 'Business term',
        surface: 'photo',
        backgroundImage: '/existing-category-photo.webp',
        variant: 'entity',
        brandMessage: 'One language. Shared understanding.',
      },
      slots: {
        leading: '<span>Book</span>',
        metadata: '<span>Published</span>',
        action: '<button>Edit business term</button>',
      },
    })
    expect(wrapper.find('h1').text()).toBe('Employee')
    expect(wrapper.find('.marketplace-page-header__action-group button').text()).toBe(
      'Edit business term',
    )
    expect(wrapper.text()).toContain('Published')
    expect(wrapper.attributes('data-header-surface')).toBe('photo')
    expect(wrapper.attributes('style')).toContain('/existing-category-photo.webp')
  })

  it('preserves navigation link semantics and the complete accessible breadcrumb name', () => {
    // Route links remain ordinary links; visual shortening never removes the actual hierarchy name.
    const navigation = mount(MarketplacePageNavigation, {
      props: { scope: 'main', wrap: true },
      slots: { default: '<a href="#business-terms/242" aria-current="page">Overview</a>' },
    })
    expect(navigation.attributes('role')).toBeUndefined()
    expect(navigation.find('.marketplace-page-navigation').classes()).toContain(
      'marketplace-page-navigation--wrap',
    )
    expect(navigation.vm.element).toBe(navigation.find('nav').element)
    expect(navigation.find('a').attributes('href')).toBe('#business-terms/242')
    const title = 'A very long business term name that remains available to assistive technology'
    const breadcrumb = mount(AppBreadcrumb, {
      props: { items: [{ label: 'Home', href: '#discover' }, { label: title }] },
    })
    expect(breadcrumb.find('[aria-current="page"]').text()).toBe(title)
    expect(breadcrumb.find('[aria-current="page"]').attributes('title')).toBe(title)
  })
})
