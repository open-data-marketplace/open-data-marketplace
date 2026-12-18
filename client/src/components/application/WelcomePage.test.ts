import { flushAsyncViews as flushPromises } from '../../testUtils'
import { shallowMount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import WelcomePage from './WelcomePage.vue'
import { getEffectiveCapabilities } from '../../services/authorization'
import type { EffectiveCapabilities } from '../../services/generated/effective_capabilities'
import { ApiError, request } from '../../services/auth'

const user = {
  id: 41,
  username: 'agent-user',
  firstname: 'Agent',
  lastname: 'User',
  email: 'agent@example.test',
  role: 'guest' as const,
  is_disabled: false,
  roles_and_responsibilities: [],
}
const administrator = { ...user, role: 'admin' as const }

describe('Not Found routing', () => {
  it.each([
    'a-route-that-does-not-exist',
    'products/not-existing',
    'business-layer/not-existing',
    'business-rules/not-existing',
  ])('keeps the shell and failing URL for %s with no meaningless retry', async (route) => {
    window.history.replaceState(null, '', `#${route}`)
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ ready: false })),
    )
    const page = shallowMount(WelcomePage, { props: { user } })
    try {
      await flushPromises()
      expect(page.find('header').exists()).toBe(true)
      const missing = page.getComponent({ name: 'MarketplaceNotFound' })
      expect(missing.attributes('retryable')).toBeUndefined()
      expect(window.location.hash).toBe(`#${route}`)
      missing.vm.$emit('catalogue')
      await flushPromises()
      expect(window.location.hash).toBe('#products')
      expect(page.findComponent({ name: 'DataProductsOverview' }).exists()).toBe(true)
    } finally {
      page.unmount()
    }
  })

  it('replaces only a completed primary 404 and remounts the entity when retrying', async () => {
    window.history.replaceState(null, '', '#products/999')
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ detail: 'private diagnostic' }, { status: 404 })),
    )
    const page = shallowMount(WelcomePage, { props: { user } })
    try {
      await flushPromises()
      expect(page.findComponent({ name: 'MarketplaceNotFound' }).exists()).toBe(false)
      await expect(request('/data-products/999', 'GET')).rejects.toMatchObject({ status: 404 })
      await flushPromises()
      const missing = page.getComponent({ name: 'MarketplaceNotFound' })
      expect(missing.attributes('retryable')).toBe('')
      expect(page.findComponent({ name: 'DataProductConsumerDetail' }).exists()).toBe(false)
      missing.vm.$emit('retry')
      await flushPromises()
      expect(page.findComponent({ name: 'DataProductConsumerDetail' }).exists()).toBe(true)
      expect(window.location.hash).toBe('#products/999')
    } finally {
      page.unmount()
    }
  })

  it.each([
    [404, 'MarketplaceNotFound'],
    [403, 'Access denied'],
    [500, 'Access could not be verified'],
  ])(
    'classifies an entity capability response %s without changing its meaning',
    async (status, expected) => {
      window.history.replaceState(null, '', '#products/999/edit')
      vi.mocked(getEffectiveCapabilities).mockImplementation(async (resource_type) => {
        if (resource_type === 'data_product') throw new ApiError('private diagnostic', status)
        return { resource_type }
      })
      vi.stubGlobal(
        'fetch',
        vi.fn(async () => Response.json({ ready: false })),
      )
      const page = shallowMount(WelcomePage, { props: { user } })
      try {
        await flushPromises()
        expect(page.findComponent({ name: 'MarketplaceNotFound' }).exists()).toBe(status === 404)
        if (status !== 404) expect(page.get('h1').text()).toBe(expected)
        expect(page.text()).not.toContain('private diagnostic')
      } finally {
        page.unmount()
      }
    },
  )
})

afterEach(() => {
  // Each navigation test starts from the ordinary Marketplace landing route.
  window.history.replaceState(null, '', '#discover')
  vi.unstubAllGlobals()
})

it('passes Domain tab queries through the shell and preserves the detail on history changes', async () => {
  window.history.replaceState(null, '', '#domains/10?tab=business-terms')
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json({ ready: true, reason: 'ready' })),
  )
  const page = shallowMount(WelcomePage, { props: { user } })
  try {
    await flushPromises()
    const detail = page.getComponent({ name: 'DomainConsumerDetail' })
    expect(detail.attributes('domain-id')).toBe('10')
    expect(detail.attributes('route-query')).toBe('tab=business-terms')
    detail.vm.$emit('navigate', 'domains/10?tab=stewards')
    await flushPromises()
    expect(window.location.hash).toBe('#domains/10?tab=stewards')
    expect(detail.attributes('route-query')).toBe('tab=stewards')
    window.history.replaceState(null, '', '#domains/10?tab=business-terms')
    window.dispatchEvent(new HashChangeEvent('hashchange'))
    await flushPromises()
    expect(detail.attributes('route-query')).toBe('tab=business-terms')
    expect(page.getComponent({ name: 'DomainConsumerDetail' }).vm).toBe(detail.vm)
  } finally {
    page.unmount()
  }
})

it.each([
  ['data-quality', true],
  ['data-quality/checks', true],
  ['data-quality/datasets', true],
  ['data-quality/unknown', false],
])('dispatches only supported Data Quality routes: %s', async (route, supported) => {
  window.history.replaceState(null, '', `#${route}`)
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json({ ready: true, reason: 'ready' })),
  )
  const page = shallowMount(WelcomePage, { props: { user } })
  try {
    await flushPromises()
    expect(page.findComponent({ name: 'DataQualityOverview' }).exists()).toBe(supported)
  } finally {
    page.unmount()
  }
})

it('opens the mixed Asset editor when logical mapping is allowed and metadata editing is restricted', async () => {
  // Section permissions must not be collapsed into a single metadata permission at the outer route.
  window.history.replaceState(null, '', '#assets/5/edit')
  vi.mocked(getEffectiveCapabilities).mockImplementation(async (resource_type) => ({
    resource_type,
    edit: false,
    manage_logical_mappings: true,
  }))
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json({ ready: false })),
  )
  const page = shallowMount(WelcomePage, { props: { user: administrator } })
  try {
    await flushPromises()
    expect(page.findComponent({ name: 'DataAssetEditPage' }).exists()).toBe(true)
    expect(page.text()).not.toContain('Access denied')
  } finally {
    page.unmount()
  }
})

it('retains a verified editor during a contribution restriction and explains denied direct URLs', async () => {
  // A Settings change blocks the editor's submission instead of unmounting its authored values.
  const restriction = {
    code: 'DOMAIN_CONTRIBUTION_DISABLED' as const,
    action: 'edit' as const,
    group: 'delivery_consumption' as const,
    domain_id: 11,
    message: 'Delivery & consumption contributions are disabled. Ask an administrator.',
  }
  let restricted = false
  vi.mocked(getEffectiveCapabilities).mockImplementation(async (resource_type) => ({
    resource_type,
    edit: !restricted,
    contribution_restriction: restricted ? restriction : null,
  }))
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json({ ready: false })),
  )
  window.history.replaceState(null, '', '#products/30/edit')
  const page = shallowMount(WelcomePage, { props: { user: administrator } })
  try {
    await flushPromises()
    const editor = page.findComponent({ name: 'EditDataProductPage' }).vm
    restricted = true
    await page.setProps({ user: { ...administrator } })
    await flushPromises()
    expect(page.findComponent({ name: 'EditDataProductPage' }).vm).toBe(editor)
  } finally {
    page.unmount()
  }
  const direct = shallowMount(WelcomePage, { props: { user: administrator } })
  try {
    await flushPromises()
    expect(direct.findComponent({ name: 'EditDataProductPage' }).exists()).toBe(false)
    expect(direct.get('[role="alert"]').text()).toContain(restriction.message)
  } finally {
    direct.unmount()
  }
})

it.each([
  ['signed-in', user],
  ['public', undefined],
] as const)(
  'opens removed domain discovery links in the %s Data Domain catalogue',
  async (_mode, currentUser) => {
    // Existing bookmarks must reach the same live catalogue as the homepage's Browse domains action.
    window.history.replaceState(null, '', '#catalogue-domains')
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ ready: true, reason: 'ready' })),
    )
    const wrapper = shallowMount(WelcomePage, {
      props: { user: currentUser, publicMode: !currentUser },
    })
    try {
      await flushPromises()
      expect(window.location.hash).toBe('#domains')
      expect(wrapper.findComponent({ name: 'DomainsDiscovery' }).exists()).toBe(true)
      expect(wrapper.findComponent({ name: 'MarketplaceHome' }).exists()).toBe(false)
    } finally {
      wrapper.unmount()
    }
  },
)

describe('global agent navigation', () => {
  it('recognizes the direct Source System creation URL with the existing management access gate', async () => {
    window.history.replaceState(null, '', '#admin/technical-metadata/source-systems/create')
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ create: true, edit: true })),
    )
    const wrapper = shallowMount(WelcomePage, { props: { user: administrator } })
    try {
      await flushPromises()
      const management = wrapper.findComponent({ name: 'TechnicalMetadataAdmin' })
      expect(management.exists()).toBe(true)
      expect(management.attributes('creating-source')).toBe('true')
      expect(management.attributes('source-system-id')).toBe('0')
      expect(management.attributes('active-tab')).toBe('source-systems')
    } finally {
      wrapper.unmount()
    }
  })

  it('opens the personal issue workspace from the profile menu', async () => {
    // The personal shortcut must use its own route while retaining the shared issue component.
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ ready: true, reason: 'ready' })),
    )
    const wrapper = shallowMount(WelcomePage, { props: { user } })
    try {
      await flushPromises()
      await wrapper.get('.profile-panel a[href="#my-issues"]').trigger('click')
      await flushPromises()
      expect(window.location.hash).toBe('#my-issues')
      expect(wrapper.findComponent({ name: 'DataIssuesOverview' }).exists()).toBe(true)
    } finally {
      wrapper.unmount()
    }
  })
  it('opens the live catalogue with personal ownership selected from an existing catalogue view', async () => {
    window.history.replaceState(null, '', '#products?q=risk&page=3')
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ ready: true, reason: 'ready' })),
    )
    const wrapper = shallowMount(WelcomePage, { props: { user } })
    try {
      await flushPromises()
      const link = wrapper.get('.profile-panel a[href="#products?mine=true"]')
      expect(link.text()).toBe('My data products')
      await link.trigger('click')
      await flushPromises()
      expect(window.location.hash).toBe('#products?mine=true')
      expect(wrapper.findComponent({ name: 'DataProductsOverview' }).exists()).toBe(true)
      const firstCatalogue = wrapper.findComponent({ name: 'DataProductsOverview' }).element
      window.history.replaceState(null, '', '#products')
      await link.trigger('click')
      await flushPromises()
      expect(window.location.hash).toBe('#products?mine=true')
      expect(wrapper.findComponent({ name: 'DataProductsOverview' }).element).not.toBe(
        firstCatalogue,
      )
    } finally {
      wrapper.unmount()
    }
  })

  it('opens the agent directly from the navbar icon without opening the profile menu', async () => {
    // Catalogue tabs keep their space while the agent remains a keyboard-accessible destination.
    window.history.replaceState(null, '', '#discover')
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ ready: true, reason: 'ready' })),
    )
    const wrapper = shallowMount(WelcomePage, { props: { user } })
    await flushPromises()
    try {
      expect(wrapper.find('.primary-navigation [href="#ask-the-agent"]').exists()).toBe(false)
      const launcher = wrapper.get('a[aria-label="Ask the Agent"]')
      expect(launcher.attributes('title')).toBe('Ask the Agent')
      expect(launcher.element.closest('.header-utilities')).not.toBeNull()
      expect(launcher.element.closest('.profile-panel')).toBeNull()
      expect(launcher.classes()).toContain('icon-button')
      expect(launcher.get('.icon').attributes('aria-hidden')).toBe('true')
      expect(wrapper.get('.profile-menu').attributes('open')).toBeUndefined()
      expect(launcher.attributes('aria-current')).toBeUndefined()
      await launcher.trigger('click')
      await flushPromises()
      expect(window.location.hash).toBe('#ask-the-agent')
      expect(launcher.attributes('aria-current')).toBe('page')
      expect(wrapper.findComponent({ name: 'AgentPage' }).exists()).toBe(true)
    } finally {
      wrapper.unmount()
    }
  })

  describe('Data Management Maturity navigation', () => {
    it('shows the report in More for private-workspace administrators', async () => {
      vi.stubGlobal(
        'fetch',
        vi.fn(async () => Response.json({ count: 0, read: true, create: true, edit: true })),
      )
      const wrapper = shallowMount(WelcomePage, {
        props: { user: administrator, publicMode: false },
      })
      await flushPromises()
      try {
        expect(wrapper.find('a[href="#data-management-maturity"]').exists()).toBe(true)
        expect(wrapper.get('.more-navigation').text()).toContain('Data management maturity')
      } finally {
        wrapper.unmount()
      }
    })

    it.each(['admin', 'central_data_steward'] as const)(
      'opens the report for %s while the catalogue is public using read authority',
      async (role) => {
        vi.mocked(getEffectiveCapabilities).mockImplementation(async (resourceType) => ({
          resource_type: resourceType,
          read: true,
          edit: false,
        }))
        vi.stubGlobal(
          'fetch',
          vi.fn(async () => Response.json({ count: 0 })),
        )
        const wrapper = shallowMount(WelcomePage, {
          props: { user: { ...administrator, role }, publicMode: true },
        })
        await flushPromises()
        try {
          const link = wrapper.get('a[href="#data-management-maturity"]')
          await link.trigger('click')
          await flushPromises()
          expect(window.location.hash).toBe('#data-management-maturity')
          expect(wrapper.findComponent({ name: 'DataManagementMaturityPage' }).exists()).toBe(true)
          expect(getEffectiveCapabilities).toHaveBeenCalledWith('data_management_maturity', {})
        } finally {
          wrapper.unmount()
        }
      },
    )

    it.each([undefined, user, { ...user, role: 'admin' as const, is_disabled: true }])(
      'does not offer the report to unauthorized viewers',
      async (viewer) => {
        window.history.replaceState(null, '', '#data-management-maturity')
        vi.stubGlobal(
          'fetch',
          vi.fn(async () => Response.json({ count: 0, read: true })),
        )
        const wrapper = shallowMount(WelcomePage, {
          props: { user: viewer, publicMode: true },
        })
        try {
          await flushPromises()
          expect(wrapper.find('a[href="#data-management-maturity"]').exists()).toBe(false)
          expect(wrapper.findComponent({ name: 'DataManagementMaturityPage' }).exists()).toBe(false)
        } finally {
          wrapper.unmount()
        }
      },
    )
  })

  it('does not expose the agent launcher to anonymous visitors', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ ready: true, reason: 'ready' })),
    )
    const wrapper = shallowMount(WelcomePage)
    try {
      await flushPromises()
      expect(wrapper.find('.agent-launcher').exists()).toBe(false)
    } finally {
      wrapper.unmount()
    }
  })
})

describe('My Tasks navigation count', () => {
  it('shows the combined ownership and contract approval count in the profile menu', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), 'http://localhost')
        if (url.pathname.endsWith('/ownership-tasks/me/summary'))
          return Response.json({ open: 2, completed: 3 })
        if (url.pathname.endsWith('/reviews/me/summary'))
          return Response.json({ pending: 1, approved: 0, rejected: 0, completed_by_me: 4 })
        return Response.json({ ready: true, reason: 'ready' })
      }),
    )
    const wrapper = shallowMount(WelcomePage, { props: { user } })
    try {
      await flushPromises()
      // The menu stays closed: the badge must already be visible in the header.
      expect(wrapper.get<HTMLDetailsElement>('.profile-menu').element.open).toBe(false)
      expect(wrapper.get('.profile-menu summary .profile-task-count--header').text()).toBe('3')
      const link = wrapper.get('.profile-menu a[href="#my-tasks"]')
      expect(link.get('.profile-task-count').text()).toBe('3')
      expect(link.attributes('aria-label')).toBe('My tasks, 3 outstanding actions')
    } finally {
      wrapper.unmount()
    }
  })

  it('refreshes the profile count when the My Tasks page reports updated queues', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ ready: true, reason: 'ready' })),
    )
    window.history.replaceState(null, '', '#my-tasks')
    const wrapper = shallowMount(WelcomePage, { props: { user } })
    try {
      await flushPromises()
      wrapper.findComponent({ name: 'MyTasksPage' }).vm.$emit('count-change', 3)
      await flushPromises()
      expect(wrapper.get('.profile-menu a[href="#my-tasks"] .profile-task-count').text()).toBe('3')
      expect(wrapper.get('.profile-menu summary .profile-task-count--header').text()).toBe('3')
    } finally {
      wrapper.unmount()
    }
  })
})

describe('skip to content', () => {
  it.each(['discover', 'search?q=customer&type=data_product&page=2', 'business-terms/30'])(
    'focuses the content without replacing the %s route',
    async (route) => {
      // Keyboard activation must preserve both the selected page and its search state.
      window.history.replaceState(null, '', `#${route}`)
      const wrapper = shallowMount(WelcomePage, { props: { user }, attachTo: document.body })
      try {
        await flushPromises()
        const originalUrl = window.location.href
        const historyLength = window.history.length
        const content = wrapper.get('#main-content')
        const renderedPage = content.element.firstElementChild
        const skipLink = wrapper.get<HTMLAnchorElement>('.skip-link')
        skipLink.element.focus()
        expect(document.activeElement).toBe(skipLink.element)

        const activation = new MouseEvent('click', { bubbles: true, cancelable: true })
        skipLink.element.dispatchEvent(activation)
        await flushPromises()

        expect(activation.defaultPrevented).toBe(true)
        expect(document.activeElement).toBe(content.element)
        expect(window.location.href).toBe(originalUrl)
        expect(window.history.length).toBe(historyLength)
        expect(content.element.firstElementChild).toBe(renderedPage)
      } finally {
        wrapper.unmount()
      }
    },
  )
})

describe('workspace visual theme scope', () => {
  it.each([
    ['discover', false],
    ['business-terms/30', true],
  ])('keeps the approved landing page isolated on %s', async (route, workspaceTheme) => {
    window.history.replaceState(null, '', `#${route}`)
    const wrapper = shallowMount(WelcomePage, { props: { user } })
    try {
      await flushPromises()
      expect(wrapper.get('.marketplace-app').classes().includes('marketplace-app--workspace')).toBe(
        workspaceTheme,
      )
    } finally {
      wrapper.unmount()
    }
  })
})

describe('application footer', () => {
  it.each(['discover', 'business-terms/30'])(
    'does not show the marketplace branding below %s',
    async (route) => {
      window.history.replaceState(null, '', `#${route}`)
      vi.stubGlobal(
        'fetch',
        vi.fn(async () => Response.json({ ready: true, reason: 'ready' })),
      )
      const wrapper = shallowMount(WelcomePage, { props: { user } })
      try {
        await flushPromises()
        expect(wrapper.find('footer.footer').exists()).toBe(false)
        expect(wrapper.text()).not.toContain('Data Marketplace')
      } finally {
        wrapper.unmount()
      }
    },
  )
})

describe('encoded deep-link routes', () => {
  it('opens a product detail route and replaces its encoded separator with a slash', async () => {
    window.history.replaceState(null, '', '#products%2F23')
    const wrapper = shallowMount(WelcomePage, { props: { user } })
    try {
      await flushPromises()
      expect(window.location.hash).toBe('#products/23')
    } finally {
      wrapper.unmount()
    }
  })
})

describe('application domain navigation', () => {
  it('opens the application-domain overview from primary navigation', async () => {
    // Every signed-in person can discover application domains independently of data domains.
    const wrapper = shallowMount(WelcomePage, { props: { user } })
    try {
      const link = wrapper.get('.primary-navigation [href="#application-domains"]')
      await link.trigger('click')
      await flushPromises()
      expect(window.location.hash).toBe('#application-domains')
      expect(wrapper.findComponent({ name: 'ApplicationDomainsOverview' }).exists()).toBe(true)
      expect(wrapper.find('[href="#admin/application-domains"]').exists()).toBe(false)
    } finally {
      wrapper.unmount()
    }
  })
})

describe('remembered search state', () => {
  afterEach(() => sessionStorage.clear())

  it('opens header destinations without a search remembered from an earlier visit', async () => {
    // A search typed on Home or Data products must not silently filter the next visit.
    sessionStorage.setItem('marketplace.view-return:anonymous:products', 'q=International')
    sessionStorage.setItem('marketplace.view-return:anonymous:discover', 'q=International')
    window.history.replaceState(null, '', '#domains')
    const wrapper = shallowMount(WelcomePage, { props: { user } })
    try {
      await wrapper.get('.primary-navigation [href="#products"]').trigger('click')
      await flushPromises()
      expect(window.location.hash).toBe('#products')
      await wrapper.get('a.brand').trigger('click')
      await flushPromises()
      expect(window.location.hash).toBe('#discover')
    } finally {
      wrapper.unmount()
    }
  })

  it('returns to the remembered catalogue search after cancelling an edit', async () => {
    sessionStorage.setItem('marketplace.view-return:anonymous:products', 'q=International')
    window.history.replaceState(null, '', '#products/7/edit')
    const wrapper = shallowMount(WelcomePage, { props: { user } })
    try {
      await flushPromises()
      wrapper.findComponent({ name: 'EditDataProductPage' }).vm.$emit('cancel')
      await flushPromises()
      expect(window.location.hash).toBe('#products?q=International')
    } finally {
      wrapper.unmount()
    }
  })
})

describe('Application Domain Owner source management', () => {
  it('lets explicit Filter Group members reach Source systems without source operation rights', async () => {
    vi.mocked(getEffectiveCapabilities).mockResolvedValue({
      resource_type: 'source_system',
      access_filter_groups: true,
      create: false,
      scan: false,
      edit: false,
    })
    const wrapper = shallowMount(WelcomePage, { props: { user } })
    try {
      await flushPromises()
      expect(
        wrapper.get('.more-panel a[href="#admin/technical-metadata/source-systems"] strong').text(),
      ).toBe('Source Systems')
      await wrapper.get('a[href="#admin/technical-metadata/source-systems"]').trigger('click')
      await flushPromises()
      expect(wrapper.findComponent({ name: 'TechnicalMetadataAdmin' }).exists()).toBe(true)
      window.location.hash = '#admin/technical-metadata/source-systems/2'
      window.dispatchEvent(new HashChangeEvent('hashchange'))
      await flushPromises()
      expect(wrapper.findComponent({ name: 'TechnicalMetadataAdmin' }).exists()).toBe(true)
      expect(wrapper.text()).not.toContain('Access denied')
      expect(wrapper.find('a[href="#settings"]').exists()).toBe(false)
    } finally {
      wrapper.unmount()
    }
  })
  it('opens source management without exposing metamodel administration', async () => {
    // Canonical owner capabilities add operations without granting configuration authority.
    vi.mocked(getEffectiveCapabilities).mockResolvedValue({
      resource_type: 'source_system',
      scan: true,
      edit_description: true,
      access_filter_groups: true,
      create: false,
      edit: false,
    })
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () =>
          new Response(
            JSON.stringify({
              resource_type: 'source_system',
              create: false,
              edit: false,
              scan: true,
            }),
            { status: 200 },
          ),
      ),
    )
    const wrapper = shallowMount(WelcomePage, { props: { user } })
    try {
      await flushPromises()
      const link = wrapper.get('a[href="#admin/technical-metadata/source-systems"]')
      expect(link.get('strong').text()).toBe('Source Systems')
      await link.trigger('click')
      await flushPromises()
      const management = wrapper.findComponent({ name: 'TechnicalMetadataAdmin' })
      expect(management.exists()).toBe(true)
      expect(management.attributes('source-systems-only')).toBe('true')
      expect(wrapper.find('a[href="#settings"]').exists()).toBe(false)
    } finally {
      wrapper.unmount()
    }
  })
})

describe('unavailable agent navigation', () => {
  it.each([false, 'error'])(
    'hides assistance and blocks the direct agent route: %s',
    async (state) => {
      // Missing credentials and readiness failures must both preserve ordinary browsing.
      vi.stubGlobal(
        'fetch',
        vi.fn(async () => {
          if (state === 'error') throw new Error('Unavailable')
          return Response.json({ ready: false, reason: 'missing_credentials' })
        }),
      )
      window.history.replaceState(null, '', '#ask-the-agent')
      const wrapper = shallowMount(WelcomePage, { props: { user } })
      try {
        expect(wrapper.find('.agent-launcher').exists()).toBe(false)
        await flushPromises()
        expect(wrapper.find('.agent-launcher').exists()).toBe(false)
        expect(wrapper.findComponent({ name: 'AgentPage' }).exists()).toBe(false)
        expect(wrapper.findComponent({ name: 'MarketplaceHome' }).exists()).toBe(true)
      } finally {
        wrapper.unmount()
      }
    },
  )
})

describe('CDE governance navigation', () => {
  it('opens the governance overview and stable-ID detail for signed-in readers', async () => {
    // Reading designations is available independently of domain maintenance responsibilities.
    window.history.replaceState(null, '', '#critical-data-elements')
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ ready: false })),
    )
    const wrapper = shallowMount(WelcomePage, { props: { user } })
    try {
      await flushPromises()
      expect(wrapper.findComponent({ name: 'CDEOverview' }).exists()).toBe(true)
      wrapper
        .findComponent({ name: 'CDEOverview' })
        .vm.$emit('navigate', 'critical-data-elements/12')
      await flushPromises()
      expect(window.location.hash).toBe('#critical-data-elements/12')
      expect(wrapper.findComponent({ name: 'CDEDetail' }).attributes('id')).toBe('12')
      expect(
        wrapper
          .get('.primary-navigation a[href="#critical-data-elements"]')
          .attributes('aria-current'),
      ).toBe('page')
    } finally {
      wrapper.unmount()
    }
  })
})

describe('approved compact navigation', () => {
  it('keeps account and More disclosures mutually exclusive for pointer and keyboard entry', async () => {
    // Catalogue navigation must not compete with an account popup for the same header space.
    const wrapper = shallowMount(WelcomePage, { props: { user }, attachTo: document.body })
    try {
      const profile = wrapper.get<HTMLDetailsElement>('.profile-menu')
      const more = wrapper.get('.more-trigger')
      profile.element.open = true
      await more.trigger('click')
      expect(profile.element.open).toBe(false)
      expect(more.attributes('aria-expanded')).toBe('true')
      profile.element.open = true
      await profile.trigger('toggle')
      expect(more.attributes('aria-expanded')).toBe('false')
      await more.trigger('keydown', { key: 'ArrowDown' })
      expect(profile.element.open).toBe(false)
      expect(more.attributes('aria-expanded')).toBe('true')
    } finally {
      wrapper.unmount()
    }
  })
  it('dismisses account navigation after browser history changes the page', async () => {
    // Back/Forward should expose the destination page without leaving an account panel over it.
    const wrapper = shallowMount(WelcomePage, { props: { user }, attachTo: document.body })
    try {
      const profile = wrapper.get<HTMLDetailsElement>('.profile-menu')
      profile.element.open = true
      window.history.replaceState({ marketplacePosition: 1 }, '', '#products')
      window.dispatchEvent(new PopStateEvent('popstate'))
      await flushPromises()
      expect(profile.element.open).toBe(false)
    } finally {
      wrapper.unmount()
    }
  })
  it('keeps primary destinations ordered and additional catalogue links grouped', async () => {
    // The compact header changes presentation, while every destination keeps the existing dispatcher.
    const wrapper = shallowMount(WelcomePage, { props: { user }, attachTo: document.body })
    try {
      // Until browser measurement completes, all destinations remain available in More.
      expect(wrapper.findAll('.primary-navigation > a')).toHaveLength(0)
      expect(wrapper.findAll('.more-panel section h2').map((heading) => heading.text())).toEqual([
        'Marketplace',
        'Governance',
        'Architecture',
        'Integration',
      ])
      expect(wrapper.findAll('.more-panel section strong').map((link) => link.text())).toEqual([
        'Home',
        'Data products',
        'Use cases',
        'Data assets',
        'Glossaries',
        'Business rules',
        'Data issues',
        'Data quality',
        'Business layer',
        'Business terms',
        'Critical data elements',
        'Classifications',
        'Tags',
        'Data domains',
        'Application domains',
        'Source Systems',
        'Logical data models',
        'Developer portal',
      ])
      // Catalogue navigation retains each entity's theme-aware identity instead of action orange.
      expect(wrapper.findAll('.more-panel__icon').map((tile) => tile.attributes('style'))).toEqual([
        undefined,
        'background-color: var(--entity-data-product-background);',
        'background-color: var(--entity-use-case-background);',
        'background-color: var(--entity-data-asset-background);',
        'background-color: var(--entity-glossary-background);',
        'background-color: var(--entity-business-rule-background);',
        'background-color: var(--entity-data-domain-background);',
        'background-color: var(--entity-data-asset-background);',
        'background-color: light-dark(var(--green-050), var(--green-900));',
        'background-color: var(--entity-glossary-background);',
        'background-color: var(--entity-critical-data-element-background);',
        'background-color: var(--entity-classification-background);',
        'background-color: var(--entity-tag-background);',
        'background-color: var(--entity-data-domain-background);',
        'background-color: var(--entity-application-domain-background);',
        'background-color: var(--entity-data-domain-background);',
        'background-color: var(--entity-logical-data-model-background);',
        undefined,
      ])
      expect(wrapper.get('.more-panel a[href="#data-issues"]').attributes('href')).toBe(
        '#data-issues',
      )
      const more = wrapper.get('.more-navigation')
      await more.get('button').trigger('click')
      await more.trigger('keydown', { key: 'Escape' })
      expect(more.get('button').attributes('aria-expanded')).toBe('false')
      expect(document.activeElement).toBe(more.get('button').element)
      await more.get('button').trigger('click')
      await wrapper.get('.brand').trigger('click')
      expect(more.get('button').attributes('aria-expanded')).toBe('false')
      expect(wrapper.get('.more-panel a[href="#tags"]').attributes('disabled')).toBeUndefined()
      await wrapper.get('.more-panel a[href="#tags"]').trigger('click')
      await flushPromises()
      expect(window.location.hash).toBe('#tags')
      expect(wrapper.findComponent({ name: 'TagsOverview' }).exists()).toBe(true)
      await wrapper.get('.more-panel a[href="#application-domains"]').trigger('click')
      await flushPromises()
      expect(window.location.hash).toBe('#application-domains')
    } finally {
      wrapper.unmount()
    }
  })
})

describe('Collection relationship authorization', () => {
  it.each([
    'business-layer/collections/32/relationship-types',
    'glossary/32/relationship-types',
    'glossary/32/relationships',
  ])('keeps the readable relationship overview available at %s', async (route) => {
    // Browsing recorded relationships is independent of contribution rights; their APIs retain visibility checks.
    window.history.replaceState(null, '', `#${route}`)
    vi.mocked(getEffectiveCapabilities).mockResolvedValue({
      resource_type: 'glossary',
      manage_relationships: false,
    })
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json({ ready: false })),
    )
    const wrapper = shallowMount(WelcomePage, { props: { user } })
    try {
      await flushPromises()
      expect(wrapper.text()).not.toContain('Access denied')
      expect(wrapper.text()).not.toContain('Access could not be verified')
      expect(wrapper.text()).not.toContain('Access denied')
      const page = wrapper.findComponent({
        name: route.endsWith('/relationships') ? 'GlossaryRelationshipsPage' : 'GlossaryDetailPage',
      })
      expect(page.exists()).toBe(true)
    } finally {
      wrapper.unmount()
    }
  })

  it.each(['denied', 'error'] as const)(
    'keeps relationship records visible when authoring permission is %s',
    async (state) => {
      // A denied write check must not replace the readable record; its loader still enforces read visibility.
      window.history.replaceState(null, '', '#business-layer/collections/32/relationship-types')
      if (state === 'error')
        vi.mocked(getEffectiveCapabilities).mockRejectedValue(new Error('Unavailable'))
      else
        vi.mocked(getEffectiveCapabilities).mockResolvedValue({
          resource_type: 'glossary',
          manage_relationships: false,
        })
      vi.stubGlobal(
        'fetch',
        vi.fn(async () => Response.json({ ready: false })),
      )
      const wrapper = shallowMount(WelcomePage, { props: { user } })
      try {
        await flushPromises()
        expect(wrapper.text()).not.toContain('Access denied')
        expect(wrapper.findComponent({ name: 'GlossaryDetailPage' }).exists()).toBe(true)
        expect(wrapper.text()).not.toContain('Access could not be verified')
      } finally {
        wrapper.unmount()
      }
    },
  )
})

describe('same-account permission refresh', () => {
  it.each([true, false])(
    'retains the editor during revalidation and applies the refreshed edit decision %s',
    async (allowed) => {
      // Signing in again must preserve a draft while the server rechecks this exact editing scope.
      window.history.replaceState(null, '', '#products/30/edit')
      let refresh = false
      let finishRefresh: ((value: EffectiveCapabilities) => void) | undefined
      vi.mocked(getEffectiveCapabilities).mockImplementation((resourceType, context) => {
        if (resourceType === 'data_product' && context?.resourceId === 30 && refresh)
          return new Promise<EffectiveCapabilities>((resolve) => {
            finishRefresh = resolve
          })
        return Promise.resolve({ resource_type: resourceType, read: true, edit: true })
      })
      vi.stubGlobal(
        'fetch',
        vi.fn(async () => Response.json({ ready: false })),
      )
      const wrapper = shallowMount(WelcomePage, { props: { user } })
      try {
        await flushPromises()
        const original = wrapper.findComponent({ name: 'EditDataProductPage' })
        expect(original.exists()).toBe(true)
        const instance = original.vm
        refresh = true
        await wrapper.setProps({ user: { ...user } })
        await flushPromises()
        expect(finishRefresh).toBeDefined()
        expect(wrapper.findComponent({ name: 'EditDataProductPage' }).exists()).toBe(true)
        expect(wrapper.findComponent({ name: 'EditDataProductPage' }).vm).toBe(instance)
        expect(wrapper.get('#main-content').attributes('aria-busy')).toBe('true')
        // A denial still removes protected content; retained drafts never bypass a fresh decision.
        finishRefresh!({ resource_type: 'data_product', edit: allowed })
        await flushPromises()
        expect(wrapper.findComponent({ name: 'EditDataProductPage' }).exists()).toBe(allowed)
        if (allowed)
          expect(wrapper.findComponent({ name: 'EditDataProductPage' }).vm).toBe(instance)
        else expect(wrapper.text()).toContain('Access denied')
        expect(wrapper.get('#main-content').attributes('aria-busy')).toBeUndefined()
      } finally {
        finishRefresh?.({ resource_type: 'data_product', edit: allowed })
        wrapper.unmount()
      }
    },
  )
})

it('opens Filter Groups for team members without source configuration authority', async () => {
  // The Filter Group workspace uses the group's own server permissions.
  window.history.replaceState(
    null,
    '',
    '#admin/technical-metadata/source-systems/12/filter-groups?group=4&groupTab=rules',
  )
  vi.mocked(getEffectiveCapabilities).mockResolvedValue({
    resource_type: 'source_system',
    edit: false,
  })
  const wrapper = shallowMount(WelcomePage, { props: { user } })
  try {
    await flushPromises()
    const management = wrapper.findComponent({ name: 'TechnicalMetadataAdmin' })
    expect(management.exists()).toBe(true)
    expect(management.attributes('source-detail-tab')).toBe('filter-groups')
    expect(wrapper.text()).not.toContain('Access denied')
  } finally {
    wrapper.unmount()
  }
})

it('opens the canonical Soda Catalog mapping route', async () => {
  window.history.replaceState(
    null,
    '',
    '#admin/technical-metadata/source-systems/13/catalog-mapping',
  )
  vi.mocked(getEffectiveCapabilities).mockResolvedValue({
    resource_type: 'source_system',
    read: true,
    scan: true,
    edit: true,
  })

  const wrapper = shallowMount(WelcomePage, { props: { user: { ...user, role: 'admin' } } })
  try {
    await flushPromises()
    const management = wrapper.findComponent({ name: 'TechnicalMetadataAdmin' })
    expect(management.exists()).toBe(true)
    expect(management.attributes('source-detail-tab')).toBe('catalog-mapping')
    expect(wrapper.findComponent({ name: 'MarketplaceNotFound' }).exists()).toBe(false)
  } finally {
    wrapper.unmount()
  }
})

it.each(['mapping-groups', 'data-sources'])('does not open the retired %s route', async (path) => {
  window.history.replaceState(null, '', `#admin/technical-metadata/source-systems/13/${path}`)
  const wrapper = shallowMount(WelcomePage, { props: { user: { ...user, role: 'admin' } } })
  try {
    await flushPromises()
    expect(wrapper.findComponent({ name: 'TechnicalMetadataAdmin' }).exists()).toBe(false)
    expect(wrapper.findComponent({ name: 'MarketplaceNotFound' }).exists()).toBe(true)
  } finally {
    wrapper.unmount()
  }
})

it.each(['create', '1/settings', '1/edit'])(
  'denies source configuration route %s to an operational owner',
  async (suffix) => {
    // Direct URLs must not reopen privileged setup when an owner has only description and scan access.
    window.history.replaceState(null, '', `#admin/technical-metadata/source-systems/${suffix}`)
    vi.mocked(getEffectiveCapabilities).mockResolvedValue({
      resource_type: 'source_system',
      scan: true,
      edit_description: true,
      create: false,
      edit: false,
    })
    const wrapper = shallowMount(WelcomePage, { props: { user } })
    try {
      await flushPromises()
      expect(wrapper.findComponent({ name: 'TechnicalMetadataAdmin' }).exists()).toBe(false)
      expect(wrapper.text()).toContain('Access denied')
    } finally {
      wrapper.unmount()
    }
  },
)

it.each([undefined, 'guest', 'central_data_steward', 'admin'] as const)(
  'allows the move route only for a signed-in administrator: %s',
  async (role) => {
    // Broad resource capabilities cannot replace the platform administrator role for moving Assets.
    window.history.replaceState(null, '', '#admin/technical-metadata/move-assets')
    vi.mocked(getEffectiveCapabilities).mockResolvedValue({
      resource_type: 'technical_metadata',
      read: true,
      edit: true,
    })
    const wrapper = shallowMount(WelcomePage, {
      props: { user: role ? { ...user, role } : undefined },
    })
    try {
      await flushPromises()
      const management = wrapper.findComponent({ name: 'TechnicalMetadataAdmin' })
      expect(management.exists()).toBe(role === 'admin')
      if (role === 'admin') expect(management.attributes('can-move-assets')).toBe('true')
      else if (role) expect(wrapper.text()).toContain('Access denied')
      else expect(wrapper.findComponent({ name: 'AuthenticationRequiredPage' }).exists()).toBe(true)
    } finally {
      wrapper.unmount()
    }
  },
)
