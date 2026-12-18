vi.mock('../../services/auth', async (original) => ({
  ...(await original<typeof import('../../services/auth')>()),
  // Owner search has a separate bounded response and must not consume saved-form fixtures.
  searchUserOwnerOptions: vi.fn(async () => ({
    items: users.map((user) => ({
      id: user.id,
      display_name: `${user.firstname} ${user.lastname}`,
      email: user.email,
    })),
    total: users.length,
  })),
}))
// Keep optional inventory reads independent from the form submission fixtures.
vi.mock('../../services/domainStatistics', () => ({
  getDomainEditorCounts: vi.fn(async () => {
    throw new Error('Unavailable')
  }),
}))
vi.mock('../../services/domains', async (original) => ({
  ...(await original<typeof import('../../services/domains')>()),
  getDomainStewards: vi.fn(async () => {
    throw new Error('Unavailable')
  }),
}))
import { getDomainEditorCounts } from '../../services/domainStatistics'
import { getDomainStewards } from '../../services/domains'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import CreateDomainPage from './CreateDomainPage.vue'
import DomainIconBadge from './DomainIconBadge.vue'
import { chooseSelectOption } from '../../testUtils'
import { DEFAULT_DOMAIN_ICON, resolveDomainIcon } from './domainIcons'

// Failed assertions must not leave forms or teleported choices mounted for the next test.
enableAutoUnmount(afterEach)

const currentUser = {
  id: 1,
  username: 'alice',
  firstname: 'Alice',
  lastname: 'Example',
  email: 'alice@example.com',
  is_disabled: false,
  roles_and_responsibilities: [],
  role: 'admin' as const,
}
const domain = {
  id: 10,
  name: 'Finance',
  description: 'Financial reporting',
  functional_owner_id: 1,
  icon: 'chart-no-axes-combined',
}
const users = [
  currentUser,
  {
    id: 2,
    username: 'jane.doe',
    firstname: 'Jane',
    lastname: 'Doe',
    email: 'jane@example.com',
    is_disabled: false,
    roles_and_responsibilities: [],
    role: 'guest' as const,
  },
]
const domains = [
  domain,
  {
    id: 11,
    name: 'Business',
    description: '',
    functional_owner_id: 1,
    icon: null,
    parent_domain_id: null,
  },
]

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

afterEach(() => vi.unstubAllGlobals())

describe('CreateDomainPage edit mode', () => {
  it.each([10, 11])('shows only verified counts for Domain %i', async (id) => {
    // A real zero is different from missing dates. Users include owners and are not a steward count.
    vi.mocked(getDomainEditorCounts).mockResolvedValueOnce({
      data_products: id === 10 ? 0 : 4,
      business_terms: 12,
      use_cases: 2,
    })
    vi.mocked(getDomainStewards).mockResolvedValueOnce({
      domain_owner: { id: 1, display_name: 'Owner', email: 'owner@example.test' },
      assignments: [],
      permissions: { can_manage_stewards: true },
    })
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse(users))
        .mockResolvedValueOnce(jsonResponse(domains)),
    )
    const wrapper = mount(CreateDomainPage, {
      props: { currentUser, domain: domains.find((row) => row.id === id) },
    })
    await flushPromises()
    expect(getDomainEditorCounts).toHaveBeenLastCalledWith(id)
    expect(getDomainStewards).toHaveBeenLastCalledWith(id)
    expect(wrapper.findAll('.domain-information-list strong').map((item) => item.text())).toEqual([
      id === 10 ? '0' : '4',
      '12',
      '2',
      '0',
      'Unavailable',
      'Unavailable',
    ])
  })

  it.each(['inventory', 'stewards'])(
    'shows available facts while %s is pending and after it fails',
    async (pending) => {
      // A slow optional lookup must never hide verified facts or disrupt the administrator's draft.
      let fail!: (reason: Error) => void
      const delayed = new Promise<never>((_, reject) => {
        fail = reject
      })
      if (pending === 'inventory') {
        vi.mocked(getDomainEditorCounts).mockReturnValueOnce(delayed)
        vi.mocked(getDomainStewards).mockResolvedValueOnce({
          domain_owner: { id: 1, display_name: 'Owner', email: 'owner@example.test' },
          assignments: [],
          permissions: { can_manage_stewards: true },
        })
      } else {
        vi.mocked(getDomainStewards).mockReturnValueOnce(delayed)
        vi.mocked(getDomainEditorCounts).mockResolvedValueOnce({
          data_products: 0,
          business_terms: 12,
          use_cases: 2,
        })
      }
      vi.stubGlobal(
        'fetch',
        vi
          .fn()
          .mockResolvedValueOnce(jsonResponse(users))
          .mockResolvedValueOnce(jsonResponse(domains)),
      )
      const wrapper = mount(CreateDomainPage, { props: { currentUser, domain } })
      await flushPromises()
      const facts = () =>
        wrapper.findAll('.domain-information-list strong').map((item) => item.text())
      const expected =
        pending === 'inventory'
          ? ['Unavailable', 'Unavailable', 'Unavailable', '0', 'Unavailable', 'Unavailable']
          : ['0', '12', '2', 'Unavailable', 'Unavailable', 'Unavailable']
      expect(facts()).toEqual(expected)
      await wrapper.get('#domain-name').setValue('Finance draft')
      fail(new Error('Unavailable'))
      await flushPromises()
      expect(facts()).toEqual(expected)
      expect(wrapper.get<HTMLInputElement>('#domain-name').element.value).toBe('Finance draft')
      expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeUndefined()
    },
  )

  it('creates a subdomain with a fixed parent and no parent lookup or selector', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(users))
      .mockResolvedValueOnce(jsonResponse({ ...domain, id: 12, parent_domain_id: domain.id }))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(CreateDomainPage, {
      props: { currentUser: { ...currentUser, role: 'guest' }, parentDomain: domain },
    })
    await flushPromises()
    expect(wrapper.get('#create-domain-title').text()).toBe('Create new subdomain')
    expect(wrapper.find('#domain-parent').exists()).toBe(false)
    expect(wrapper.find('nav[aria-label="Breadcrumb"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('Create a subdomain of Finance.')
    await wrapper.get('#domain-name').setValue('Claims')
    await chooseSelectOption(wrapper, 'domain-owner', 'Jane Doe')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(fetchMock).toHaveBeenLastCalledWith(
      '/api/domains',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({
          name: 'Claims',
          description: '',
          functional_owner_id: 2,
          icon: DEFAULT_DOMAIN_ICON,
          parent_domain_id: domain.id,
        }),
      }),
    )
    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(wrapper.emitted('created')).toHaveLength(1)
  })

  it('keeps the real domain fields, owner permissions and update API payload', async () => {
    const updated = {
      ...domain,
      name: 'Finance and planning',
      functional_owner_id: 2,
      parent_domain_id: 11,
    }
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(users))
      .mockResolvedValueOnce(jsonResponse(domains))
      .mockResolvedValueOnce(jsonResponse(updated))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(CreateDomainPage, { props: { currentUser, domain } })
    await flushPromises()

    expect(wrapper.get('h1').text()).toBe('Finance')
    expect(wrapper.get('#domain-name').element).toHaveProperty('value', 'Finance')
    expect(wrapper.get('#domain-description').element).toHaveProperty(
      'value',
      'Financial reporting',
    )
    expect(
      wrapper.get('.domain-edit-header .domain-icon-badge').attributes('data-entity-icon'),
    ).toBe('network')
    // An unavailable snapshot must leave all six facts unknown without disabling editing.
    expect(wrapper.findAll('.domain-information-list strong').map((item) => item.text())).toEqual(
      Array(6).fill('Unavailable'),
    )
    await wrapper.get('#domain-parent').trigger('click')
    await flushPromises()
    const parentOptions = Array.from(
      document.querySelectorAll('#domain-parent-listbox [role="option"]'),
      (option) => option.textContent ?? '',
    )
    expect(parentOptions).toContain('Business')
    expect(parentOptions).not.toContain('Finance')
    await wrapper.get('#domain-parent').trigger('keydown', { key: 'Escape' })
    await chooseSelectOption(wrapper, 'domain-parent', 'Business')

    await wrapper.get('#domain-name').setValue('Finance and planning')
    await chooseSelectOption(wrapper, 'domain-owner', 'Jane Doe')
    expect(
      (wrapper.get('.domain-form-actions .save-button').element as HTMLButtonElement).disabled,
    ).toBe(false)
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(fetchMock).toHaveBeenNthCalledWith(
      3,
      '/api/domains/10',
      expect.objectContaining({
        method: 'PUT',
        body: JSON.stringify({
          name: 'Finance and planning',
          description: 'Financial reporting',
          functional_owner_id: 2,
          icon: 'chart-no-axes-combined',
          parent_domain_id: 11,
        }),
      }),
    )
    expect(wrapper.emitted('updated')).toBeTruthy()
  })

  it('cancels pending icon choices and saves a confirmed icon with the domain', async () => {
    const updated = { ...domain, icon: 'shield' }
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(users))
      .mockResolvedValueOnce(jsonResponse(domains))
      .mockResolvedValueOnce(jsonResponse(updated))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(CreateDomainPage, { props: { currentUser, domain } })
    await flushPromises()

    await wrapper.get('.entity-icon-field__copy button').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('.icon-picker__item')).toHaveLength(32)
    await wrapper.get('#icon-picker-search').setValue('risk')
    expect(
      wrapper.findAll('.icon-picker__item').map((item) => item.attributes('aria-label')),
    ).toEqual(['Shield'])
    await wrapper.get('[aria-label="Shield"]').trigger('click')
    await wrapper.get('.icon-picker__actions .secondary-button').trigger('click')
    await flushPromises()

    expect(wrapper.findComponent(DomainIconBadge).props('icon')).toBe('chart-no-axes-combined')
    expect(
      (wrapper.get('.domain-form-actions .save-button').element as HTMLButtonElement).disabled,
    ).toBe(true)
    expect(fetchMock).toHaveBeenCalledTimes(2)

    await wrapper.get('.entity-icon-field__copy button').trigger('click')
    await flushPromises()
    await wrapper.get('#icon-picker-search').setValue('risk')
    await wrapper.get('[aria-label="Shield"]').trigger('click')
    await wrapper.get('.icon-picker__actions .save-button').trigger('click')
    await flushPromises()

    expect(wrapper.findComponent(DomainIconBadge).props('icon')).toBe('shield')
    expect(
      (wrapper.get('.domain-form-actions .save-button').element as HTMLButtonElement).disabled,
    ).toBe(false)
    expect(fetchMock).toHaveBeenCalledTimes(2)

    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(fetchMock).toHaveBeenNthCalledWith(
      3,
      '/api/domains/10',
      expect.objectContaining({
        method: 'PUT',
        body: JSON.stringify({
          name: 'Finance',
          description: 'Financial reporting',
          functional_owner_id: 1,
          icon: 'shield',
          parent_domain_id: null,
        }),
      }),
    )
  })

  it('uses the neutral default icon when creating a domain', async () => {
    const created = {
      id: 12,
      name: 'Claims',
      description: '',
      functional_owner_id: 1,
      icon: DEFAULT_DOMAIN_ICON,
    }
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(users))
      .mockRejectedValueOnce(new Error('Unable to load domains.'))
      .mockResolvedValueOnce(jsonResponse(created))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(CreateDomainPage, { props: { currentUser } })
    await flushPromises()

    expect(wrapper.findComponent(DomainIconBadge).props('icon')).toBe(DEFAULT_DOMAIN_ICON)
    expect(resolveDomainIcon('removed-icon')).toBe(resolveDomainIcon(DEFAULT_DOMAIN_ICON))
    expect(wrapper.get('#domain-parent').attributes('disabled')).toBeDefined()
    await wrapper.get('#domain-name').setValue('Claims')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(fetchMock).toHaveBeenNthCalledWith(
      3,
      '/api/domains',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({
          name: 'Claims',
          description: '',
          functional_owner_id: 1,
          icon: DEFAULT_DOMAIN_ICON,
          parent_domain_id: null,
        }),
      }),
    )
    expect(wrapper.emitted('created')).toBeTruthy()
  })

  it('excludes descendants and can clear a stored parent without changing other fields', async () => {
    // Clearing the hierarchy is an explicit edit; children cannot become their own ancestor.
    const nested = { ...domain, parent_domain_id: 11 }
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(users))
      .mockResolvedValueOnce(
        jsonResponse([
          ...domains,
          { ...domain, id: 12, name: 'Child domain', parent_domain_id: 10 },
          { ...domain, id: 13, name: 'Grandchild domain', parent_domain_id: 12 },
        ]),
      )
      .mockResolvedValueOnce(jsonResponse({ ...nested, parent_domain_id: null }))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(CreateDomainPage, { props: { currentUser, domain: nested } })
    await flushPromises()
    expect(wrapper.get('#domain-parent').text()).toContain('Business')
    await wrapper.get('#domain-parent').trigger('click')
    await flushPromises()
    const choices = [...document.querySelectorAll('#domain-parent-listbox [role="option"]')].map(
      (option) => option.textContent,
    )
    expect(choices).not.toContain('Finance')
    expect(choices).not.toContain('Child domain')
    expect(choices).not.toContain('Grandchild domain')
    await wrapper.get('#domain-parent').trigger('keydown', { key: 'Escape' })
    await chooseSelectOption(wrapper, 'domain-parent', 'No parent (top-level)')
    expect(wrapper.get('.save-button').attributes('disabled')).toBeUndefined()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const [, options] = fetchMock.mock.lastCall as [string, RequestInit]
    expect(JSON.parse(options.body as string)).toMatchObject({
      name: 'Finance',
      parent_domain_id: null,
    })
  })

  it('preserves the stored parent when hierarchy lookup fails during another edit', async () => {
    // A directory outage must never silently detach a domain from its existing parent.
    const nested = { ...domain, parent_domain_id: 11 }
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(users))
      .mockRejectedValueOnce(new Error('Unavailable'))
      .mockResolvedValueOnce(jsonResponse({ ...nested, name: 'Finance curated' }))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(CreateDomainPage, { props: { currentUser, domain: nested } })
    await flushPromises()
    expect(wrapper.get('#domain-parent').attributes('disabled')).toBeDefined()
    expect(wrapper.get('#domain-parent').text()).toContain('Domain #11')
    await wrapper.get('#domain-name').setValue('Finance curated')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const [, options] = fetchMock.mock.lastCall as [string, RequestInit]
    expect(JSON.parse(options.body as string)).toMatchObject({
      name: 'Finance curated',
      parent_domain_id: 11,
    })
  })

  it('retries the parent lookup and saves a selected parent when creating a domain', async () => {
    // Users can recover hierarchy choices without losing the domain details already entered.
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(users))
      .mockRejectedValueOnce(new Error('Unavailable'))
      .mockResolvedValueOnce(jsonResponse(domains))
      .mockResolvedValueOnce(
        jsonResponse({ ...domain, id: 20, name: 'Claims', parent_domain_id: 11 }),
      )
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(CreateDomainPage, { props: { currentUser } })
    await flushPromises()
    await wrapper.get('#domain-name').setValue('Claims')
    const retry = wrapper
      .findAll('button')
      .find((button) => button.text() === 'Retry loading parent domains')!
    await retry.trigger('click')
    await flushPromises()
    await chooseSelectOption(wrapper, 'domain-parent', 'Business')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const [, options] = fetchMock.mock.lastCall as [string, RequestInit]
    expect(JSON.parse(options.body as string)).toMatchObject({
      name: 'Claims',
      parent_domain_id: 11,
    })
    expect(wrapper.emitted('created')).toBeTruthy()
  })
})
