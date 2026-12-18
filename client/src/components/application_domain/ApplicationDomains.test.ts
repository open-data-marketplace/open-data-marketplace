import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import CreateApplicationDomainPage from './CreateApplicationDomainPage.vue'
import ApplicationDomainsOverview from './ApplicationDomainsOverview.vue'
import type { AppSelectOption } from '../shared/AppSelect.vue'
import { chooseSelectOption } from '../../testUtils'
import type { User } from '../../services/auth'
import type { ApplicationDomain } from '../../services/applicationDomains'

vi.mock('elkjs/lib/elk-api.js', () => ({
  default: class {
    async layout(graph: {
      children: { id: string; width: number; height: number }[]
      edges: { id: string; sources: string[]; targets: string[] }[]
    }) {
      return {
        children: graph.children.map((node, index) => ({
          ...node,
          x: index * 300,
          y: 0,
        })),
        edges: graph.edges,
      }
    }
  },
}))

const admin: User = {
  id: 1,
  username: 'alice',
  firstname: 'Alice',
  lastname: 'Example',
  email: 'alice@example.test',
  is_disabled: false,
  roles_and_responsibilities: [],
  role: 'admin',
}
const domains: ApplicationDomain[] = [
  {
    id: 10,
    name: 'Insurance',
    description: 'Insurance applications',
    application_domain_owner_id: 1,
    parent_application_domain_id: null,
  },
  {
    id: 11,
    name: 'Claims',
    description: 'Claims handling',
    application_domain_owner_id: 2,
    parent_application_domain_id: 10,
  },
  {
    id: 12,
    name: 'Claims processing',
    description: 'Operational workflow',
    application_domain_owner_id: 2,
    parent_application_domain_id: 11,
  },
  {
    id: 20,
    name: 'Banking',
    description: 'Banking applications',
    application_domain_owner_id: 1,
    parent_application_domain_id: null,
  },
]
const originalShowModal = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'showModal')
const originalClose = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'close')
let failLoad = false
let failSave = false
let failSources = false
let sourceDomainIds: number[] = []
let records: ApplicationDomain[]
let fetcher: ReturnType<typeof vi.fn>

function mountOverview(props: { currentUser?: User; managed?: boolean }) {
  return mount(ApplicationDomainsOverview, {
    props,
    global: { stubs: { VueFlow: true } },
  })
}

beforeEach(() => {
  // Keep each workflow independent while exercising real services, schemas and shared controls.
  records = domains.map((domain) => ({ ...domain }))
  window.localStorage.removeItem('marketplace.application-domains.view')
  failLoad = false
  failSave = false
  failSources = false
  sourceDomainIds = []
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.open = true
    },
  })
  Object.defineProperty(HTMLDialogElement.prototype, 'close', {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.open = false
    },
  })
  fetcher = vi.fn((url: string, options: RequestInit) => {
    if (url.includes('/application-domain-explorer/sources?'))
      return Promise.resolve(
        failSources
          ? Response.json({ detail: 'Unavailable' }, { status: 503 })
          : Response.json({ items: [], total: 0 }),
      )
    if (url.includes('/source-systems?'))
      return Promise.resolve(
        failSources
          ? Response.json({ detail: 'Unavailable' }, { status: 503 })
          : Response.json({
              items: sourceDomainIds.map((id, index) => ({
                id: index + 1,
                application_domain_id: id,
              })),
              total: sourceDomainIds.length,
            }),
      )
    if (url.includes('/users/identities'))
      return Promise.resolve(
        Response.json([admin, { ...admin, id: 2, username: 'bob', firstname: 'Bob' }]),
      )
    if (options.method === 'POST' || options.method === 'PUT' || options.method === 'DELETE')
      return Promise.resolve(
        failSave
          ? Response.json({ detail: 'The domain changed. Please retry.' }, { status: 409 })
          : Response.json(records[0]),
      )
    return Promise.resolve(
      failLoad ? Response.json({ detail: 'Unavailable' }, { status: 503 }) : Response.json(records),
    )
  })
  vi.stubGlobal('fetch', fetcher)
})
afterEach(() => {
  // Restore native dialog behavior for other Marketplace component tests.
  if (originalShowModal)
    Object.defineProperty(HTMLDialogElement.prototype, 'showModal', originalShowModal)
  else delete (HTMLDialogElement.prototype as Partial<HTMLDialogElement>).showModal
  if (originalClose) Object.defineProperty(HTMLDialogElement.prototype, 'close', originalClose)
  else delete (HTMLDialogElement.prototype as Partial<HTMLDialogElement>).close

  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('application domain form', () => {
  it('creates name, description, owner and parent without icon controls or placeholder metadata', async () => {
    // A successful create closes the draft only after the canonical API accepts it.
    const wrapper = mount(CreateApplicationDomainPage, { props: { currentUser: admin } })
    await flushPromises()
    expect(wrapper.text()).not.toContain('Domain icon')
    expect(wrapper.text()).not.toContain('Data products')
    await wrapper.get('#application-domain-name').setValue(' New field ')
    await wrapper.get('#application-domain-description').setValue('Real-world activity')
    await chooseSelectOption(wrapper, 'application-domain-parent', 'Insurance')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const write = fetcher.mock.calls.find(([, options]) => options.method === 'POST')!
    expect(JSON.parse(write[1].body as string)).toEqual({
      name: 'New field',
      description: 'Real-world activity',
      application_domain_owner_id: 1,
      parent_application_domain_id: 10,
    })
    expect(wrapper.emitted('created')).toHaveLength(1)
    wrapper.unmount()
  })

  it('preselects a parent when the existing create form is opened for a child domain', async () => {
    // The map uses the same authorized creation form and supplies only its parent context.
    const wrapper = mount(CreateApplicationDomainPage, {
      props: { currentUser: admin, initialParentId: 10 },
    })
    await flushPromises()
    const parent = wrapper
      .findAllComponents({ name: 'AppSelect' })
      .find((component) => component.props('id') === 'application-domain-parent')!
    expect(parent.props('modelValue')).toBe(10)
    wrapper.unmount()
  })

  it('excludes descendants and disables destinations that would create a fourth level', async () => {
    // A moved branch has to fit entirely within the hierarchy's three levels.
    const wrapper = mount(CreateApplicationDomainPage, {
      props: { currentUser: admin, domain: domains[0] },
    })
    await flushPromises()
    const parent = wrapper
      .findAllComponents({ name: 'AppSelect' })
      .find((component) => component.props('id') === 'application-domain-parent')!
    const options = parent.props('options') as AppSelectOption<number | null>[]
    expect(options.map((option) => option.value)).toEqual([null, 20])
    expect(options.find((option) => option.value === 20)?.disabled).toBe(true)
    wrapper.unmount()
    const create = mount(CreateApplicationDomainPage, { props: { currentUser: admin } })
    await flushPromises()
    const choices = create
      .findAllComponents({ name: 'AppSelect' })
      .find((component) => component.props('id') === 'application-domain-parent')!
      .props('options') as AppSelectOption<number | null>[]
    expect(choices.find((option) => option.value === 12)?.disabled).toBe(true)
    expect(choices.find((option) => option.value === 11)?.disabled).toBe(false)
    create.unmount()
  })

  it('allows an owner to edit metadata and clear the parent without transferring ownership', async () => {
    // An assigned owner can promote their domain to a root but cannot change its accountable person.
    const owner = { ...admin, id: 2, role: 'guest' as const }
    const wrapper = mount(CreateApplicationDomainPage, {
      props: { currentUser: owner, domain: domains[1] },
    })
    await flushPromises()
    expect(wrapper.get('#application-domain-owner').attributes('disabled')).toBeDefined()
    await chooseSelectOption(wrapper, 'application-domain-parent', 'No parent (top-level)')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const write = fetcher.mock.calls.find(([, options]) => options.method === 'PUT')!
    expect(JSON.parse(write[1].body as string).parent_application_domain_id).toBeNull()
    expect(wrapper.emitted('updated')).toHaveLength(1)
    wrapper.unmount()
  })

  it('retains a rejected draft and shows server error text for retry', async () => {
    // Failed saves must not discard business metadata already entered by the author.
    failSave = true
    const wrapper = mount(CreateApplicationDomainPage, { props: { currentUser: admin } })
    await flushPromises()
    await wrapper.get('#application-domain-name').setValue('New domain')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('The domain changed')
    expect((wrapper.get('#application-domain-name').element as HTMLInputElement).value).toBe(
      'New domain',
    )
    expect(wrapper.emitted('created')).toBeUndefined()
    failSave = false
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.emitted('created')).toHaveLength(1)
    wrapper.unmount()
  })

  it('blocks saving after a lookup failure and supports retry without clearing an existing parent', async () => {
    // Failed choice loading must never replace an existing parent with an accidental root.
    failLoad = true
    const wrapper = mount(CreateApplicationDomainPage, {
      props: { currentUser: admin, domain: domains[1] },
    })
    await flushPromises()
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    await wrapper.get('#application-domain-name').setValue('Updated Claims')
    failLoad = false
    await wrapper.get('.form-feedback button').trigger('click')
    await flushPromises()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    const write = fetcher.mock.calls.find(([, options]) => options.method === 'PUT')!
    expect(JSON.parse(write[1].body as string).parent_application_domain_id).toBe(10)
    wrapper.unmount()
  })

  it('rejects blank names and prevents unrelated people from editing', async () => {
    // Invalid drafts and unauthorized callers never reach a write endpoint.
    const wrapper = mount(CreateApplicationDomainPage, { props: { currentUser: admin } })
    await flushPromises()
    await wrapper.get('form').trigger('submit')
    expect(wrapper.get('[role="alert"]').text()).toContain('name is required')
    expect(fetcher.mock.calls.some(([, options]) => options.method === 'POST')).toBe(false)
    wrapper.unmount()
    const other = mount(CreateApplicationDomainPage, {
      props: { currentUser: { ...admin, id: 3, role: 'guest' }, domain: domains[0] },
    })
    await flushPromises()
    expect(other.find('form').exists()).toBe(false)
    expect(other.get('[role="alert"]').text()).toContain('cannot manage')
    other.unmount()
  })
})

describe('application domain overview', () => {
  it.each(['signed-in', 'public', 'empty', 'unavailable'] as const)(
    'shows direct source-system counts in the %s list',
    async (state) => {
      sourceDomainIds = state === 'signed-in' ? [10, 10, 20] : []
      failSources = state === 'unavailable'
      if (state === 'public') records[0] = { ...records[0], source_system_count: 7 }
      window.localStorage.setItem('marketplace.application-domains.view', 'list')
      const wrapper = mountOverview(state === 'signed-in' ? { currentUser: admin } : {})
      await flushPromises()
      expect(wrapper.findAll('thead th').map((cell) => cell.text())).toContain('Source systems')
      expect(wrapper.findAll('.source-system-count').map((cell) => cell.text())).toEqual(
        state === 'signed-in'
          ? ['2', '0', '0', '1']
          : state === 'public'
            ? ['7', '0', '0', '0']
            : state === 'unavailable'
              ? Array(4).fill('Unavailable')
              : ['0', '0', '0', '0'],
      )
      wrapper.unmount()
    },
  )

  it('defaults to the map and preserves owner names, parent data and search in the list view', async () => {
    // Readers can discover domains by business description or accountable person.
    const wrapper = mountOverview({ currentUser: admin })
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Application domains at your organization')
    const hero = wrapper.get('.marketplace-page-frame > .application-domains-hero')
    expect(hero.attributes('data-hero-family')).toBe('application-domain')
    expect(hero.attributes('data-hero-variant')).toBe('graphical')
    expect(hero.attributes('style')).toContain('hero-application-domain-calm.svg')
    const header = hero.get('.application-domains-header')
    expect(header.find('nav[aria-label="Breadcrumb"]').exists()).toBe(true)
    expect(header.get('.marketplace-page-header').attributes('data-header-variant')).toBe('banner')
    expect(header.find('.entity-hero-icon').exists()).toBe(true)
    expect(header.find('.create-button').exists()).toBe(true)
    expect(wrapper.get('.domains-page').find('#domain-search').exists()).toBe(true)
    expect(
      wrapper.get('div[aria-label="Application domain view"] button').attributes('aria-pressed'),
    ).toBe('true')
    await wrapper
      .get('div[aria-label="Application domain view"] button:nth-child(2)')
      .trigger('click')
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(4)
    expect(wrapper.get('tbody').text()).toContain('Alice Example')
    expect(
      wrapper
        .findAll('tbody .entity-icon-badge use')
        .every((icon) => icon.attributes('href')?.endsWith('#database')),
    ).toBe(true)
    await wrapper.get('#domain-search').setValue('Bob')
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    await wrapper.get('#domain-search').setValue('nothing matches')
    expect(wrapper.text()).toContain('No application domains match your filters')
    await wrapper.get('.empty-state button').trigger('click')
    expect(wrapper.findAll('tbody tr')).toHaveLength(4)
    wrapper.unmount()
  })

  it('keeps map and list usable without browser preferences', async () => {
    // Denial can happen when accessing the storage object itself.
    const storage = vi.spyOn(window, 'localStorage', 'get').mockImplementation(() => {
      throw new DOMException('Storage denied', 'SecurityError')
    })
    try {
      const wrapper = mountOverview({ currentUser: admin })
      await flushPromises()
      const buttons = wrapper.findAll('div[aria-label="Application domain view"] button')
      expect(buttons[0].attributes('aria-pressed')).toBe('true')
      await buttons[1].trigger('click')
      expect(buttons[1].attributes('aria-pressed')).toBe('true')
      wrapper.unmount()
    } finally {
      storage.mockRestore()
    }
  })

  it('remembers the selected list view on the next visit', async () => {
    // View preference affects presentation only; the same overview route and data remain in use.
    const firstVisit = mountOverview({ currentUser: admin })
    await flushPromises()
    await firstVisit
      .get('div[aria-label="Application domain view"] button:nth-child(2)')
      .trigger('click')
    expect(window.localStorage.getItem('marketplace.application-domains.view')).toBe('list')
    firstVisit.unmount()

    const nextVisit = mountOverview({ currentUser: admin })
    await flushPromises()
    expect(
      nextVisit
        .get('div[aria-label="Application domain view"] button:nth-child(2)')
        .attributes('aria-pressed'),
    ).toBe('true')
    nextVisit.unmount()
  })

  it('offers creation only to administrators and editing only to the assigned owner', async () => {
    // An ordinary reader may maintain their own application domains without administrator rights.
    const wrapper = mountOverview({ currentUser: { ...admin, role: 'guest' } })
    await flushPromises()
    await wrapper
      .get('div[aria-label="Application domain view"] button:nth-child(2)')
      .trigger('click')
    await flushPromises()
    expect(wrapper.find('.create-button').exists()).toBe(false)
    expect(wrapper.get('[aria-label="Edit Insurance"]').attributes('disabled')).toBeUndefined()
    expect(wrapper.get('[aria-label="Edit Claims"]').attributes('disabled')).toBeDefined()
    await wrapper.get('[aria-label="Edit Insurance"]').trigger('click')
    expect(wrapper.findComponent(CreateApplicationDomainPage).exists()).toBe(true)
    wrapper.unmount()
  })

  it('handles empty and unavailable inventories with retry', async () => {
    // Catalogue failures are visible and can be retried independently of the rest of the application.
    failLoad = true
    const wrapper = mountOverview({ currentUser: admin, managed: true })
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('could not be loaded')
    expect(fetcher.mock.calls[0][0]).toContain('/admin/application-domains')
    failLoad = false
    records = []
    await wrapper.get('[aria-label="Retry loading application domains"]').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('No application domains have been created')
    wrapper.unmount()
  })

  it('confirms branch deletion and keeps failures inside the dialog for retry', async () => {
    // Deletion names the branch, preserves the dialog on failure and refreshes descendants on success.
    const wrapper = mountOverview({ currentUser: admin })
    await flushPromises()
    await wrapper
      .get('div[aria-label="Application domain view"] button:nth-child(2)')
      .trigger('click')
    await flushPromises()
    await wrapper.get('[aria-label="Delete Insurance"]').trigger('click')
    expect(wrapper.get('dialog').attributes('open')).toBeDefined()
    expect(wrapper.get('#delete-domain-description').text()).toContain(
      'all its child application domains',
    )
    failSave = true
    await wrapper.get('.domain-delete-dialog__confirm').trigger('click')
    await flushPromises()
    expect(wrapper.get('dialog [role="alert"]').text()).toContain('The domain changed')
    records = [domains[3]]
    failSave = false
    await wrapper.get('.domain-delete-dialog__confirm').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.get('tbody').text()).toContain('Banking')
    wrapper.unmount()
  })
})
