import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import MarketplacePage from './MarketplacePage.vue'
import MarketplacePageContainer from './MarketplacePageContainer.vue'

const breadcrumbs = [{ label: 'Home', href: '#discover' }, { label: 'Customer' }]

describe('Shared Marketplace page frame', () => {
  it('renders custom discovery artwork without assigning an entity family', () => {
    // Cross-catalogue Search shares the overview artwork and manual-dark treatment, not a Product identity.
    const wrapper = mount(MarketplacePage, {
      props: { background: 'image', image: '/search.svg', artwork: 'calm', title: 'Search' },
    })
    const hero = wrapper.get('.entity-hero--bleed')
    expect(hero.attributes('data-hero-variant')).toBe('graphical')
    expect(hero.attributes('data-hero-artwork')).toBe('calm')
    expect(hero.attributes('data-entity-theme')).toBeUndefined()
    expect(hero.attributes('style')).toContain('url(/search.svg#dark)')
    wrapper.unmount()
  })

  it('owns the gradient, integrated hierarchy, identity and shared content container', () => {
    // A page supplies catalogue content once; its hero and body cannot acquire independent gutters.
    const wrapper = mount(MarketplacePage, {
      props: { heroFamily: 'domain', title: 'Customer', breadcrumbs },
      slots: {
        'hero-metadata': '<span>Domain owner</span>',
        actions: '<button>Edit domain</button>',
        summary: '<p data-test="summary">Catalogue context</p>',
        navigation: '<nav>Overview</nav>',
        default: '<article>Domain content</article>',
      },
    })
    expect(wrapper.findAllComponents(MarketplacePageContainer)).toHaveLength(2)
    expect(wrapper.findAll('[data-page-container]')).toHaveLength(2)
    const hero = wrapper.get('.entity-hero--bleed')
    expect(hero.attributes('data-hero-variant')).toBe('neutral')
    expect(hero.attributes('style')).not.toContain('url(')
    expect(hero.findAll('.app-breadcrumb')).toHaveLength(1)
    expect(hero.get('.app-breadcrumb').attributes('data-breadcrumb-placement')).toBe('integrated')
    expect(hero.get('h1').text()).toBe('Customer')
    expect(hero.find('.entity-hero-icon').exists()).toBe(true)
    expect(hero.text()).toContain('Domain owner')
    expect(hero.get('button').text()).toBe('Edit domain')
    const content = wrapper.get('.marketplace-page-frame__content')
    expect(content.find('nav').exists()).toBe(true)
    expect(content.find('[data-test="summary"]').exists()).toBe(true)
    expect(content.get('article').text()).toBe('Domain content')
    expect(hero.find('article').exists()).toBe(false)
  })

  it('lets nested views reuse the parent container without adding a second hero', () => {
    // A glossary or issue list inside another detail page keeps that page's identity and gutters.
    const wrapper = mount(MarketplacePage, {
      props: { embedded: true, title: 'Nested issues' },
      slots: { default: '<article>Assigned issues</article>' },
    })
    expect(wrapper.find('[data-page-frame]').exists()).toBe(false)
    expect(wrapper.find('[data-page-container]').exists()).toBe(false)
    expect(wrapper.find('.entity-hero').exists()).toBe(false)
    expect(wrapper.get('.marketplace-page-frame__content').classes()).not.toContain('container')
    expect(wrapper.get('article').text()).toBe('Assigned issues')
  })

  it('preserves breadcrumb navigation events for unsaved editor guards', async () => {
    // Editors can prevent the original click while asking the user to retain or discard their work.
    const wrapper = mount(MarketplacePage, { props: { breadcrumbs, title: 'Customer' } })
    await wrapper.get('.app-breadcrumb a').trigger('click')
    const navigation = wrapper.emitted('breadcrumbNavigate')?.[0]
    expect(navigation?.[0]).toBe('#discover')
    expect(navigation?.[1]).toBeInstanceOf(MouseEvent)
  })

  it('requires an explicit image choice and preserves the same page structure', () => {
    // Overview artwork is an intentional presentation choice, independent of detail sizing.
    const wrapper = mount(MarketplacePage, {
      props: { heroFamily: 'domain', background: 'image', image: '/domain.webp', title: 'Domains' },
    })
    expect(wrapper.get('.entity-hero--bleed').attributes('style')).toContain('/domain.webp')
    expect(wrapper.get('.entity-hero--bleed').attributes('data-hero-variant')).toBe('graphical')
    expect(wrapper.findAll('.marketplace-page-frame__content')).toHaveLength(1)
  })

  it('keeps custom workflow controls and dialogs without creating business actions', async () => {
    // Migration keeps existing permissions, heading focus and dialog ownership in the calling page.
    const wrapper = mount(MarketplacePage, {
      props: { heroFamily: 'data-use-contract', breadcrumbs },
      slots: {
        header: '<header><h1>DUC-0030</h1><button>Review</button></header>',
        default: '<p>Approval evidence</p>',
        dialogs: '<dialog>Review scope</dialog>',
      },
    })
    expect(wrapper.findAll('h1')).toHaveLength(1)
    expect(wrapper.get('.entity-hero--bleed h1').text()).toBe('DUC-0030')
    expect(wrapper.get('dialog').element.parentElement).toBe(wrapper.element)
    await wrapper.setProps({ heroVisible: false })
    expect(wrapper.find('.entity-hero--bleed').exists()).toBe(false)
    expect(wrapper.text()).toContain('Approval evidence')
  })
})

it('renders a simple catalogue identity, brand message and actions through its default header', () => {
  // Browse pages share one header contract without another nested header component.
  const wrapper = mount(MarketplacePage, {
    props: {
      title: 'Tags',
      heroFamily: 'tag',
      background: 'image',
      showBrandStatement: true,
      brandMessage: 'Shared labels',
      actionScope: 'page',
    },
    slots: { actions: '<button>Manage tags</button>' },
  })
  expect(wrapper.findAll('h1')).toHaveLength(1)
  expect(wrapper.get('h1').text()).toBe('Tags')
  expect(wrapper.text()).toContain('Shared labels')
  expect(wrapper.get('[data-action-scope="page"]').text()).toContain('Manage tags')
  wrapper.unmount()
})
