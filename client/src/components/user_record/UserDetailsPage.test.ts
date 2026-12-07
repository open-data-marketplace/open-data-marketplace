import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { UserDetailResponse } from '../../services/userDetails'
import UserDetailsPage from './UserDetailsPage.vue'
import type { User } from '../../services/auth'
import DataIssuesOverview from '../data_issues/DataIssuesOverview.vue'

const { getUserDetails, getUserOwnedEntities } = vi.hoisted(() => ({
  getUserDetails: vi.fn(),
  getUserOwnedEntities: vi.fn(),
}))

vi.mock('../../services/userDetails', () => ({ getUserDetails, getUserOwnedEntities }))

const userDetails: UserDetailResponse = {
  user: {
    id: 42,
    username: 'alex.owner',
    display_name: 'Alex Owner',
    firstname: 'Alex',
    lastname: 'Owner',
    email: 'alex@example.test',
    role: 'guest',
    is_disabled: false,
    last_login_at: null,
    updated_at: '2026-10-19T00:00:00Z',
  },
  roles_and_responsibilities: { items: [], total: 0 },
  data_products: { items: [], total: 0 },
  use_cases: { items: [], total: 0 },
  data_assets: { items: [], total: 0 },
  glossaries: { items: [], total: 0 },
  business_terms: { items: [], total: 0 },
  source_systems: { items: [], total: 0 },
}
const currentUser: User = {
  id: 1,
  username: 'viewer',
  firstname: 'View',
  lastname: 'Example',
  email: 'viewer@example.test',
  role: 'admin',
  is_disabled: false,
  roles_and_responsibilities: [],
}

beforeEach(() => {
  vi.clearAllMocks()
  Object.defineProperty(Element.prototype, 'scrollIntoView', {
    configurable: true,
    value: vi.fn(),
  })
})
afterEach(() => Reflect.deleteProperty(Element.prototype, 'scrollIntoView'))

describe('UserDetailsPage', () => {
  it('routes to the shared issues view using the viewed user, keeping the profile header', async () => {
    getUserDetails.mockResolvedValue(userDetails)
    const wrapper = mount(UserDetailsPage, {
      props: { userId: 42, currentUserIsAdmin: true, currentUser },
      global: { stubs: { DataIssuesOverview: true } },
    })
    await flushPromises()
    await wrapper.get('#user-data-issues-tab').trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['users/42/data-issues']])
    expect(wrapper.get('h1').text()).toBe('Alex Owner')
    expect(wrapper.find('.user-overview-grid').exists()).toBe(false)
    expect(wrapper.getComponent(DataIssuesOverview).props('reporterId')).toBe(42)
    expect(wrapper.getComponent(DataIssuesOverview).props('currentUser')).toEqual(currentUser)
    await wrapper.setProps({ dataIssues: true, routeQuery: 'severity=high' })
    expect(wrapper.getComponent(DataIssuesOverview).props('routeQuery')).toBe('severity=high')
    await wrapper.get('#user-overview-tab').trigger('click')
    expect(wrapper.emitted('navigate')?.[1]).toEqual(['users/42?tab=user-overview'])
    await wrapper.setProps({ dataIssues: false, routeQuery: 'tab=user-overview' })
    expect(wrapper.find('.user-overview-grid').exists()).toBe(true)
    wrapper.unmount()
  })

  it('restores the issues tab from its route and reloads when the viewed user changes', async () => {
    getUserDetails.mockResolvedValue(userDetails)
    const wrapper = mount(UserDetailsPage, {
      props: { userId: 42, currentUserIsAdmin: true, currentUser, dataIssues: true },
      global: { stubs: { DataIssuesOverview: true } },
    })
    await flushPromises()
    expect(wrapper.get('#user-data-issues-tab').attributes('aria-selected')).toBe('true')
    await wrapper.setProps({ userId: 43 })
    await flushPromises()
    expect(getUserDetails).toHaveBeenLastCalledWith(43)
    expect(wrapper.getComponent(DataIssuesOverview).props('reporterId')).toBe(43)
    expect(wrapper.get('#user-data-issues-tab').attributes('aria-selected')).toBe('true')
    wrapper.unmount()
  })

  it('shows account status and the never-logged-in fallback', async () => {
    getUserDetails.mockResolvedValue(userDetails)
    const wrapper = mount(UserDetailsPage, {
      props: { userId: 42, currentUserIsAdmin: false },
    })
    await flushPromises()

    expect(wrapper.get('.user-about').text()).toContain('Account')
    expect(wrapper.get('.user-about').text()).toContain('Active')
    expect(wrapper.get('.user-about').text()).toContain('Last login')
    expect(wrapper.get('.user-about').text()).toContain('Never')
    wrapper.unmount()
  })

  it('shows disabled accounts and provides the exact login time accessibly', async () => {
    getUserDetails.mockResolvedValue({
      ...userDetails,
      user: {
        ...userDetails.user,
        is_disabled: true,
        last_login_at: '2026-10-19T08:30:00Z',
      },
    })
    const wrapper = mount(UserDetailsPage, {
      props: { userId: 42, currentUserIsAdmin: false },
    })
    await flushPromises()

    expect(wrapper.get('.user-about').text()).toContain('Disabled')
    expect(wrapper.get('.user-about time').attributes('datetime')).toBe('2026-10-19T08:30:00Z')
    expect(wrapper.get('.user-about time').attributes('title')).toBeTruthy()
    expect(wrapper.get('.user-about time').attributes('aria-label')).toContain('Last login:')
    wrapper.unmount()
  })

  it('loads all user-owned rows in filtered pages from the View all route', async () => {
    getUserDetails.mockResolvedValue({
      ...userDetails,
      data_products: {
        items: [
          {
            id: 5,
            name: 'Customer Profile',
            domain: { id: 2, name: 'Customer' },
            type: 'subject-oriented',
            status: 'published',
            last_updated: '2026-10-18T00:00:00Z',
          },
        ],
        total: 26,
      },
    })
    getUserOwnedEntities
      .mockResolvedValueOnce({
        collection: 'data-products',
        items: Array.from({ length: 25 }, (_, index) => ({
          id: index + 1,
          name: `Product ${index + 1}`,
          category: 'subject-oriented',
          status: 'published',
          context: 'Customer',
          updated_at: '2026-10-18T00:00:00Z',
          archived: null,
        })),
        total: 26,
        offset: 0,
        limit: 25,
      })
      .mockResolvedValueOnce({
        collection: 'data-products',
        items: [
          {
            id: 26,
            name: 'Product 26',
            category: 'subject-oriented',
            status: 'published',
            context: 'Customer',
            updated_at: '2026-10-18T00:00:00Z',
            archived: null,
          },
        ],
        total: 26,
        offset: 25,
        limit: 25,
      })

    const wrapper = mount(UserDetailsPage, {
      props: { userId: 42, currentUserIsAdmin: false, collection: 'data-products' },
    })
    await flushPromises()

    expect(wrapper.get('h1').text()).toBe('Alex Owner')
    expect(wrapper.find('.user-overview-grid').exists()).toBe(false)
    expect(wrapper.find('.user-ownership-grid').exists()).toBe(false)
    expect(wrapper.get('[role="tab"][aria-selected="true"]').text().replace(/\s+/g, ' ')).toBe(
      'Data products 26',
    )
    expect(getUserOwnedEntities).toHaveBeenCalledWith(42, 'data-products', 0, 25)
    expect(wrapper.text()).toContain('Product 25')

    await wrapper.get('.user-collection-pagination button:last-child').trigger('click')
    await flushPromises()

    expect(getUserOwnedEntities).toHaveBeenLastCalledWith(42, 'data-products', 25, 25)
    expect(wrapper.text()).toContain('Product 26')
    expect(wrapper.text()).toContain('Showing 26–26 of 26')

    await wrapper.get('#user-overview-tab').trigger('click')
    expect(wrapper.find('.user-collection-page').exists()).toBe(false)
    expect(wrapper.get('a[href="#users/42/data-products"]').text()).toBe('View all')

    await wrapper.get('#user-data-products-tab').trigger('click')
    expect(wrapper.text()).toContain('Product 26')
    expect(getUserOwnedEntities).toHaveBeenCalledTimes(2)
  })

  it('filters every section and restores the full summary from Overview', async () => {
    getUserDetails.mockResolvedValue({
      ...userDetails,
      roles_and_responsibilities: {
        items: [
          {
            id: 1,
            role: 'steward',
            role_label: 'Steward',
            description: 'Responsible for domain stewardship.',
            domain: { id: 2, name: 'Customer' },
          },
        ],
        total: 1,
      },
      data_products: { items: [], total: 1 },
      use_cases: { items: [], total: 1 },
      data_assets: { items: [], total: 1 },
      glossaries: { items: [], total: 1 },
      business_terms: { items: [], total: 1 },
      source_systems: { items: [], total: 1 },
    } satisfies UserDetailResponse)
    const wrapper = mount(UserDetailsPage, {
      props: { userId: 42, currentUserIsAdmin: false },
    })
    await flushPromises()

    expect(wrapper.findAll('.user-ownership-card')).toHaveLength(6)
    for (const section of [
      'roles',
      'data-products',
      'use-cases',
      'data-assets',
      'glossaries',
      'business-terms',
      'source-systems',
    ]) {
      await wrapper.get(`#user-${section}-tab`).trigger('click')

      expect(wrapper.find('#user-overview').exists()).toBe(false)
      expect(wrapper.findAll('.user-card')).toHaveLength(1)
      expect(wrapper.find(`#user-${section}`).exists()).toBe(true)
      expect(wrapper.get('[role="tab"][aria-selected="true"]').attributes('id')).toBe(
        `user-${section}-tab`,
      )
      expect(wrapper.get('[role="tabpanel"]').attributes('aria-labelledby')).toBe(
        `user-${section}-tab`,
      )
    }

    await wrapper.get('#user-overview-tab').trigger('click')
    expect(wrapper.find('#user-overview').exists()).toBe(true)
    expect(wrapper.find('#user-roles').exists()).toBe(true)
    expect(wrapper.findAll('.user-ownership-card')).toHaveLength(6)
    expect(getUserOwnedEntities).not.toHaveBeenCalled()

    await wrapper.get('#user-data-products-tab').trigger('click')
    await wrapper.setProps({ userId: 43 })
    await flushPromises()
    expect(wrapper.get('#user-overview-tab').attributes('aria-selected')).toBe('true')
  })

  it('supports keyboard selection between the available tabs', async () => {
    getUserDetails.mockResolvedValue({
      ...userDetails,
      data_products: { items: [], total: 1 },
      glossaries: { items: [], total: 1 },
    })
    const wrapper = mount(UserDetailsPage, {
      props: { userId: 42, currentUserIsAdmin: false },
      attachTo: document.body,
    })
    await flushPromises()

    for (const [from, key, to] of [
      ['overview', 'ArrowRight', 'data-products'],
      ['data-products', 'End', 'glossaries'],
      ['glossaries', 'ArrowRight', 'overview'],
      ['overview', 'ArrowLeft', 'glossaries'],
      ['glossaries', 'Home', 'overview'],
    ]) {
      await wrapper.get(`#user-${from}-tab`).trigger('keydown', { key })
      const selected = wrapper.get(`#user-${to}-tab`)
      expect(selected.attributes('aria-selected')).toBe('true')
      expect(selected.attributes('tabindex')).toBe('0')
      expect(document.activeElement).toBe(selected.element)
    }
    wrapper.unmount()
  })

  it('shows an adaptive empty state without empty role or ownership sections', async () => {
    getUserDetails.mockResolvedValue(userDetails)

    const wrapper = mount(UserDetailsPage, {
      props: { userId: 42, currentUserIsAdmin: false },
    })
    await flushPromises()

    expect(wrapper.text()).toContain('No Marketplace-owned entities are assigned to this user.')
    expect(wrapper.find('#user-roles').exists()).toBe(false)
    expect(wrapper.find('.user-ownership-grid').exists()).toBe(false)
    expect(wrapper.findAll('[role="tab"]')).toHaveLength(1)
  })

  it('keeps the loading state visible while the profile request is pending', () => {
    getUserDetails.mockReturnValue(new Promise(() => {}))

    const wrapper = mount(UserDetailsPage, {
      props: { userId: 42, currentUserIsAdmin: false },
    })

    expect(wrapper.get('[role="status"]').text()).toContain('Loading user details')
  })
})

// Application-domain responsibilities remain distinct from data-domain roles on the same profile.
describe('application-domain responsibilities on user profiles', () => {
  it('shows technical custody even when the person has no data-domain stewardship', async () => {
    // A custodian's responsibility links directly to the corresponding application-domain contacts.
    getUserDetails.mockResolvedValue({
      ...userDetails,
      application_domain_responsibilities: [
        {
          id: 8,
          role: 'data_custodian',
          role_label: 'Data Custodian',
          description: 'Safe storage and maintenance of data infrastructure.',
          application_domain: { id: 10, name: 'Insurance' },
        },
        {
          id: 9,
          role: 'application_domain_owner',
          role_label: 'Application Domain Owner',
          description: 'Accountable for the application domain.',
          application_domain: { id: 11, name: 'Claims' },
        },
      ],
    } satisfies UserDetailResponse)
    const wrapper = mount(UserDetailsPage, { props: { userId: 42, currentUserIsAdmin: false } })
    await flushPromises()
    expect(wrapper.get('#user-roles').text()).toContain('2 domain responsibilities')
    expect(wrapper.get('#user-roles').text()).toContain('Data Custodian')
    expect(wrapper.get('#user-roles').text()).toContain('Application Domain Owner')
    expect(wrapper.get('a[href="#application-domains/10/custodians"]').text()).toBe('Insurance')
    expect(wrapper.get('#user-roles').findAll('table')).toHaveLength(1)
    await wrapper.get('#user-roles-tab').trigger('click')
    expect(wrapper.get('[role="tabpanel"]').text()).toContain('Safe storage')
    wrapper.unmount()
  })
})
