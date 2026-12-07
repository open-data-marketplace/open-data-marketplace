import { confirmAction } from '../../composables/useActionConfirmation'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import DomainsOverview from './DomainsOverview.vue'
import { chooseSelectOption } from '../../testUtils'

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
const domains = [
  { id: 10, name: 'Finance', description: 'Planning data', functional_owner_id: 1 },
  { id: 11, name: 'Risk', description: 'Monitoring data', functional_owner_id: 2 },
]
const users = [
  currentUser,
  {
    id: 2,
    username: 'bob',
    firstname: 'Bob',
    lastname: 'Example',
    email: 'bob@example.com',
    is_disabled: false,
    roles_and_responsibilities: [],
    role: 'guest' as const,
  },
]

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

const originalShowModal = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'showModal')
const originalClose = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'close')

beforeEach(() => {
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.setAttribute('open', '')
    },
  })
  Object.defineProperty(HTMLDialogElement.prototype, 'close', {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.removeAttribute('open')
    },
  })
})

afterEach(() => {
  if (originalShowModal)
    Object.defineProperty(HTMLDialogElement.prototype, 'showModal', originalShowModal)
  else delete (HTMLDialogElement.prototype as Partial<HTMLDialogElement>).showModal
  if (originalClose) Object.defineProperty(HTMLDialogElement.prototype, 'close', originalClose)
  else delete (HTMLDialogElement.prototype as Partial<HTMLDialogElement>).close
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('DomainsOverview', () => {
  it.each(['admin', 'guest'] as const)(
    'lets the parent owner manage only direct subdomains as %s',
    async (role) => {
      const parent = { ...domains[0], icon: null }
      const child = { ...domains[1], name: 'Belgium', parent_domain_id: parent.id }
      const grandchild = { ...child, id: 12, name: 'Grandchild', parent_domain_id: child.id }
      const fetchMock = vi.fn(async (input: RequestInfo | URL) =>
        jsonResponse(String(input).includes('/users') ? users : [parent, child, grandchild]),
      )
      vi.stubGlobal('fetch', fetchMock)
      const wrapper = mount(DomainsOverview, {
        props: { currentUser: { ...currentUser, role }, parentDomain: parent },
      })
      await flushPromises()
      expect(wrapper.findAll('tbody tr')).toHaveLength(1)
      expect(wrapper.get('tbody').text()).toContain('Belgium')
      expect(wrapper.get('a[href="#domains/11"]').text()).toBe('Belgium')
      expect(wrapper.get('[aria-label="Edit Belgium"]').attributes('disabled')).toBeUndefined()
      expect(wrapper.get('[aria-label="Delete Belgium"]').attributes('disabled')).toBeUndefined()
      expect(wrapper.text()).toContain('Add new subdomain')
      expect(wrapper.find('.entity-hero').exists()).toBe(false)
      expect(fetchMock).not.toHaveBeenCalledWith(
        expect.stringContaining('/admin/domains'),
        expect.anything(),
      )
      await wrapper.get('[aria-label="Edit Belgium"]').trigger('click')
      await flushPromises()
      expect(wrapper.find('#domain-parent').exists()).toBe(false)
      expect(wrapper.get('#domain-name').element).toHaveProperty('value', 'Belgium')
      expect(wrapper.text()).toContain('The parent domain is fixed.')
      wrapper.unmount()
    },
  )

  it.each([null, { ...currentUser, id: 3, role: 'guest' as const }])(
    'shows direct subdomains without management controls to a non-parent owner',
    async (viewer) => {
      const parent = { ...domains[0], icon: null }
      const child = { ...domains[1], parent_domain_id: parent.id }
      vi.stubGlobal(
        'fetch',
        vi.fn(async () => jsonResponse([parent, child])),
      )
      const wrapper = mount(DomainsOverview, {
        props: { currentUser: viewer, parentDomain: parent },
      })
      await flushPromises()
      expect(wrapper.findAll('tbody tr')).toHaveLength(1)
      expect(wrapper.find('.actions-cell').exists()).toBe(false)
      expect(wrapper.text()).not.toContain('Add new subdomain')
      wrapper.unmount()
    },
  )

  it('searches real domain and owner data and filters by owner', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse(domains))
        .mockResolvedValueOnce(jsonResponse(users)),
    )
    const wrapper = mount(DomainsOverview, { props: { currentUser } })
    await flushPromises()

    expect(wrapper.get('h1').text()).toBe('Business domains at your organization')
    expect(wrapper.get('nav[aria-label="Breadcrumb"] a').attributes('href')).toBe('#discover')
    expect(wrapper.get('nav[aria-label="Breadcrumb"] [aria-current="page"]').text()).toBe('Domains')
    expect(wrapper.get('caption').text()).toContain('functional owners')
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    expect(wrapper.get('tbody').text()).toContain('Alice Example')
    expect(wrapper.find('[aria-label="Edit Finance"]').exists()).toBe(true)
    expect(wrapper.find('[aria-label="Delete Finance"]').exists()).toBe(true)
    expect(wrapper.get('thead').text()).not.toContain('Data products')
    expect(wrapper.get('thead').text()).not.toContain('Status')

    await wrapper.get('#domain-search').setValue('bob')
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.get('tbody').text()).toContain('Risk')
    expect(wrapper.get('tbody').text()).toContain('Bob Example')

    await wrapper.get('#domain-search').setValue('')
    await chooseSelectOption(wrapper, 'filter-by-owner', 'bob')
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.get('tbody').text()).toContain('Risk')

    await chooseSelectOption(wrapper, 'filter-by-owner', 'All owners')
    const confirm = vi.mocked(confirmAction).mockResolvedValue(false)
    await wrapper.get('[aria-label="Delete Finance"]').trigger('click')
    expect(confirm).not.toHaveBeenCalled()
    expect(wrapper.get('dialog').attributes()).toHaveProperty('open')
    expect(wrapper.get('#delete-domain-title').text()).toBe('Delete domain "Finance"?')
    expect(wrapper.get('#delete-domain-description').text()).toBe(
      'Delete domain "Finance" and all its child domains, glossaries, business terms, data products and use cases? Linked users will be kept and their domain assignments cleared. This cannot be undone.',
    )
    await wrapper.get('dialog .button-secondary').trigger('click')
    expect(wrapper.get('dialog').attributes()).not.toHaveProperty('open')
    expect(fetch).toHaveBeenCalledTimes(2)
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    wrapper.unmount()
  })

  it('shows the creation action when no domains exist', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValueOnce(jsonResponse([])).mockResolvedValueOnce(jsonResponse(users)),
    )
    const wrapper = mount(DomainsOverview, { props: { currentUser } })
    await flushPromises()

    expect(wrapper.get('#empty-domains-title').text()).toBe('No domains have been created')
    await wrapper.get('.empty-state .create-button').trigger('click')
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Create new domain')
    expect(wrapper.find('#domain-name').exists()).toBe(true)
  })

  it('opens the selected domain edit form from its icon action', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValueOnce(jsonResponse(domains.slice(0, 1)))
        .mockResolvedValueOnce(jsonResponse(users))
        .mockResolvedValueOnce(jsonResponse(users)),
    )
    const wrapper = mount(DomainsOverview, { props: { currentUser } })
    await flushPromises()

    await wrapper.get('[aria-label="Edit Finance"]').trigger('click')
    await flushPromises()

    expect(wrapper.get('h1').text()).toBe('Finance')
    expect((wrapper.get('#domain-name').element as HTMLInputElement).value).toBe('Finance')
  })

  it('reloads the protected admin list after deleting a domain and its descendants', async () => {
    const child = { ...domains[0], id: 12, name: 'Finance child', parent_domain_id: 10 }
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse([...domains, child]))
      .mockResolvedValueOnce(jsonResponse(users))
      .mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(jsonResponse([domains[1]]))
      .mockResolvedValueOnce(jsonResponse(users))
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(DomainsOverview, { props: { currentUser } })
    try {
      await flushPromises()
      expect(fetch).toHaveBeenNthCalledWith(
        1,
        '/api/admin/domains?offset=0&limit=100',
        expect.objectContaining({ method: 'GET' }),
      )
      await wrapper.get('[aria-label="Delete Finance"]').trigger('click')
      expect(fetch).toHaveBeenCalledTimes(2)
      await wrapper.get('.domain-delete-dialog__confirm').trigger('click')
      await flushPromises()
      expect(fetch).toHaveBeenNthCalledWith(
        3,
        '/api/domains/10',
        expect.objectContaining({ method: 'DELETE' }),
      )
      expect(fetch).toHaveBeenNthCalledWith(
        4,
        '/api/admin/domains?offset=0&limit=100',
        expect.objectContaining({ method: 'GET' }),
      )
      expect(wrapper.findAll('tbody tr')).toHaveLength(1)
      expect(wrapper.get('tbody').text()).toContain('Risk')
      expect(wrapper.text()).not.toContain('Finance child')
      expect(wrapper.get('dialog').attributes()).not.toHaveProperty('open')
    } finally {
      wrapper.unmount()
    }
  })

  it('keeps the domains and surfaces a deletion failure without reloading', async () => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(domains))
      .mockResolvedValueOnce(jsonResponse(users))
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: 'Domain could not be deleted' }), {
          status: 409,
          headers: { 'Content-Type': 'application/json' },
        }),
      )
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(DomainsOverview, { props: { currentUser } })
    try {
      await flushPromises()
      await wrapper.get('[aria-label="Delete Finance"]').trigger('click')
      await wrapper.get('.domain-delete-dialog__confirm').trigger('click')
      await flushPromises()
      expect(wrapper.get('[role="alert"]').text()).toBe('Domain could not be deleted')
      expect(wrapper.findAll('tbody tr')).toHaveLength(2)
      expect(fetch).toHaveBeenCalledTimes(3)
      expect(wrapper.get('dialog').attributes()).toHaveProperty('open')
      expect(wrapper.get('.domain-delete-dialog__confirm').attributes()).not.toHaveProperty(
        'disabled',
      )
      await wrapper.get('dialog .button-secondary').trigger('click')
      await wrapper.get('[aria-label="Delete Risk"]').trigger('click')
      expect(wrapper.get('#delete-domain-title').text()).toBe('Delete domain "Risk"?')
      expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    } finally {
      wrapper.unmount()
    }
  })

  it('cancels with Escape without deleting a domain', async () => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(domains))
      .mockResolvedValueOnce(jsonResponse(users))
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(DomainsOverview, { props: { currentUser } })
    await flushPromises()

    await wrapper.get('[aria-label="Delete Finance"]').trigger('click')
    await wrapper.get('dialog').trigger('cancel')
    expect(wrapper.get('dialog').attributes()).not.toHaveProperty('open')
    expect(fetch).toHaveBeenCalledTimes(2)
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    wrapper.unmount()
  })

  it('disables both dialog actions and blocks dismissal while deleting', async () => {
    let completeDelete!: (response: Response) => void
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(domains))
      .mockResolvedValueOnce(jsonResponse(users))
      .mockImplementationOnce(
        () =>
          new Promise<Response>((resolve) => {
            completeDelete = resolve
          }),
      )
      .mockResolvedValueOnce(jsonResponse([domains[1]]))
      .mockResolvedValueOnce(jsonResponse(users))
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(DomainsOverview, { props: { currentUser } })
    await flushPromises()

    await wrapper.get('[aria-label="Delete Finance"]').trigger('click')
    await wrapper.get('.domain-delete-dialog__confirm').trigger('click')
    expect(wrapper.get('.domain-delete-dialog__confirm').text()).toBe('Deleting...')
    expect(wrapper.findAll('dialog button:disabled')).toHaveLength(2)
    await wrapper.get('.domain-delete-dialog__confirm').trigger('click')
    await wrapper.get('dialog').trigger('cancel')
    expect(wrapper.get('dialog').attributes()).toHaveProperty('open')
    expect(fetch).toHaveBeenCalledTimes(3)

    completeDelete(new Response(null, { status: 204 }))
    await flushPromises()
    expect(wrapper.get('dialog').attributes()).not.toHaveProperty('open')
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    wrapper.unmount()
  })
})

// Each workflow starts with an independent explicit confirmation response.
vi.mock('../../composables/useActionConfirmation', () => ({ confirmAction: vi.fn() }))
beforeEach(() => vi.mocked(confirmAction).mockResolvedValue(true))
