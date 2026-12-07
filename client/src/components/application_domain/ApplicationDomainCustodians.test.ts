import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ApplicationDomainDetail from './ApplicationDomainDetail.vue'
import ApplicationDomainCustodiansPanel from './ApplicationDomainCustodiansPanel.vue'
import PersonSelect from '../shared/PersonSelect.vue'
import { chooseSelectOption } from '../../testUtils'
import type { ApplicationDomainCustodians } from '../../services/applicationDomains'

const owner = { id: 1, display_name: 'Alice Owner', email: 'alice@example.test' }
const custodian = { id: 2, display_name: 'Bob Custodian', email: 'bob@example.test' }
const candidate = { id: 3, display_name: 'Carol Technical', email: 'carol@example.test' }
const assignment = {
  id: 20,
  user: custodian,
  role: 'data_custodian' as const,
  created_at: '2026-10-22T12:00:00Z',
}
const originalShow = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'showModal')
const originalClose = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'close')
let contacts: ApplicationDomainCustodians
let fetcher: ReturnType<typeof vi.fn>
let failWrite = false
let failContacts = false

beforeEach(() => {
  // Keep permission and assignment state independent between responsibility workflows.
  contacts = {
    application_domain_owner: owner,
    assignments: [assignment],
    permissions: { can_manage_custodians: true },
  }
  failWrite = false
  failContacts = false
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
    if (url.includes('/source-systems?'))
      return Promise.resolve(
        Response.json({
          items: [{ id: 3, name: 'Policy platform', source_type: 'mysql', is_active: true }],
          total: 1,
        }),
      )
    if (url.includes('/users/identities')) return Promise.resolve(Response.json([]))
    if (url.includes('/custodians/candidates')) return Promise.resolve(Response.json([candidate]))
    if (options.method === 'POST')
      return Promise.resolve(
        failWrite
          ? Response.json({ detail: 'Conflict' }, { status: 409 })
          : Response.json({
              ...assignment,
              id: 21,
              user: candidate,
              role: JSON.parse(String(options.body)).role ?? 'data_custodian',
            }),
      )
    if (options.method === 'DELETE')
      return Promise.resolve(
        failWrite ? Response.json({}, { status: 503 }) : new Response(null, { status: 204 }),
      )
    if (url.endsWith('/custodians'))
      return Promise.resolve(
        failContacts ? Response.json({}, { status: 503 }) : Response.json(contacts),
      )
    return Promise.resolve(
      Response.json({
        id: 10,
        name: 'Insurance',
        description: 'Insurance applications',
        application_domain_owner_id: 1,
        parent_application_domain_id: null,
      }),
    )
  })
  vi.stubGlobal('fetch', fetcher)
})
afterEach(() => {
  // Restore native dialog APIs and network state for unrelated Marketplace tests.
  for (const [name, descriptor] of [
    ['showModal', originalShow],
    ['close', originalClose],
  ] as const) {
    if (descriptor) Object.defineProperty(HTMLDialogElement.prototype, name, descriptor)
    else delete (HTMLDialogElement.prototype as Partial<HTMLDialogElement>)[name]
  }
  vi.unstubAllGlobals()
})
function panel() {
  // A parent accepts saved contacts just as the domain detail page does.
  const wrapper = mount(ApplicationDomainCustodiansPanel, {
    props: {
      domainId: 10,
      domainName: 'Insurance',
      data: contacts,
      loading: false,
      loadError: false,
      'onUpdate:data': (data: ApplicationDomainCustodians) => {
        void wrapper.setProps({ data })
      },
    },
  })
  return wrapper
}

describe('application-domain technical custody', () => {
  it('shows source systems and custodians in Overview and isolates each dedicated tab', async () => {
    const wrapper = mount(ApplicationDomainDetail, { props: { domainId: 10 } })
    await flushPromises()
    expect(wrapper.get('.application-domain-sources').text()).toContain('Policy platform')
    const sourceSection = wrapper.get('.application-domain-sources')
    expect(sourceSection.findAll('th').map((cell) => cell.text())).toEqual([
      'Name',
      'Type',
      'Active',
    ])
    expect(sourceSection.get('.marketplace-status-badge').text()).toBe('Yes')
    const sourceLink = sourceSection.get('a[href="#admin/technical-metadata/source-systems/3"]')
    await sourceLink.trigger('click')
    expect(wrapper.emitted('navigate')).toContainEqual([
      'admin/technical-metadata/source-systems/3',
    ])
    expect(wrapper.find('#application-domain-responsibility-title').exists()).toBe(false)
    expect(wrapper.get('.custodians').text()).toContain('Bob Custodian')
    await wrapper.get('a[href="#application-domains/10/source-systems"]').trigger('click')
    expect(wrapper.emitted('navigate')).toContainEqual(['application-domains/10/source-systems'])
    await wrapper.setProps({ activeTab: 'source-systems' })
    await flushPromises()
    expect(wrapper.find('.custodians').exists()).toBe(false)
    expect(wrapper.get('.application-domain-sources').text()).toContain('Policy platform')
    expect(wrapper.get('.metadata-pagination').text()).toContain('Showing 1–1 of 1 source system')
    await wrapper.get('.application-domain-sources .metadata-name a').trigger('click')
    expect(
      wrapper
        .emitted('navigate')
        ?.filter((event) => event[0] === 'admin/technical-metadata/source-systems/3'),
    ).toHaveLength(2)
    await wrapper.setProps({ activeTab: 'custodians' })
    expect(wrapper.find('.application-domain-sources').exists()).toBe(false)
    expect(wrapper.get('.custodians').text()).toContain('Bob Custodian')
    wrapper.unmount()
  })

  it('distinguishes accountable owners from removable technical contacts and combines filters', async () => {
    // Owners remain visible for accountability and never receive a remove action.
    const wrapper = panel()
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    expect(wrapper.findAll('tbody button')).toHaveLength(1)
    expect(wrapper.text()).toContain('Application Domain Owner')
    await chooseSelectOption(wrapper, 'application-custodian-role', 'Data Custodian')
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.get('tbody').text()).toContain('Bob Custodian')
    await wrapper.get('#application-custodian-search').setValue('alice')
    expect(wrapper.get('tbody').text()).toContain('No matching people')
    wrapper.unmount()
  })

  it('assigns and removes Engineers independently while displaying both responsibilities', async () => {
    // One person can hold both responsibilities; removing one leaves the other visible.
    contacts.assignments.push({ ...assignment, id: 22, role: 'data_engineer' })
    const wrapper = panel()
    expect(wrapper.get('tbody').text()).toContain('Data Engineer')
    expect(wrapper.get('tbody').text()).toContain('Data Custodian')
    await wrapper.get('button[aria-label="Remove Bob Custodian as Data Engineer"]').trigger('click')
    await wrapper.get('dialog .custodian-remove').trigger('click')
    await flushPromises()
    expect(
      fetcher.mock.calls.some(
        ([url, options]) =>
          url.endsWith('/custodians/22?role=data_engineer') && options.method === 'DELETE',
      ),
    ).toBe(true)
    expect(wrapper.get('tbody').text()).toContain('Data Custodian')
    expect(wrapper.get('tbody').text()).not.toContain('Data Engineer')
    await wrapper.findAll('.custodians-header button')[1].trigger('click')
    expect(wrapper.get('dialog form h2').text()).toBe('Add data engineer')
    expect(wrapper.get('dialog form').text()).toContain('without underlying data access')
    await wrapper.get('dialog form').trigger('submit')
    expect(wrapper.get('dialog form [role="alert"]').text()).toContain('Choose a user')
    wrapper.getComponent(PersonSelect).vm.$emit('update:modelValue', candidate)
    await flushPromises()
    expect(wrapper.find('dialog form [role="alert"]').exists()).toBe(false)
    await wrapper.get('dialog form').trigger('submit')
    await flushPromises()
    expect(
      fetcher.mock.calls.some(
        ([, options]) =>
          options.method === 'POST' && JSON.parse(String(options.body)).role === 'data_engineer',
      ),
    ).toBe(true)
    expect(wrapper.get('tbody').text()).toContain('Data Engineer')
    wrapper.unmount()
  })

  it('sends only a user ID and retains a rejected assignment for retry', async () => {
    // Role and domain are fixed by this workflow, never editable request fields.
    const wrapper = panel()
    await wrapper.get('.custodians-header button').trigger('click')
    await wrapper.get('dialog form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('dialog form [role="alert"]').text()).toContain('Choose a user')
    wrapper.findComponent(PersonSelect).vm.$emit('update:modelValue', candidate)
    failWrite = true
    await wrapper.get('dialog form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('dialog form [role="alert"]').text()).toContain('already a data custodian')
    expect(wrapper.findComponent(PersonSelect).props('modelValue')).toEqual(candidate)
    expect(wrapper.get('dialog').attributes('open')).toBeDefined()
    failWrite = false
    await wrapper.get('dialog form').trigger('submit')
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(3)
    const write = fetcher.mock.calls.find(([, options]) => options.method === 'POST')!
    expect(write[0]).toBe('/api/application-domains/10/custodians')
    expect(JSON.parse(write[1].body as string)).toEqual({ user_id: 3 })
    expect(wrapper.get('dialog').attributes('open')).toBeUndefined()
    wrapper.unmount()
  })

  it('requires removal confirmation and preserves failed requests for retry', async () => {
    // Cancel changes nothing; successful removal affects only the selected custodian.
    const wrapper = panel()
    await wrapper.get('[aria-label="Remove Bob Custodian as Data Custodian"]').trigger('click')
    const dialog = wrapper.findAll('dialog')[1]
    await dialog.get('.button-secondary').trigger('click')
    expect(fetcher.mock.calls.some(([, options]) => options.method === 'DELETE')).toBe(false)
    await wrapper.get('[aria-label="Remove Bob Custodian as Data Custodian"]').trigger('click')
    failWrite = true
    await dialog.get('.custodian-remove').trigger('click')
    await flushPromises()
    expect(dialog.get('[role="alert"]').text()).toContain('could not be removed')
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    failWrite = false
    await dialog.get('.custodian-remove').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.text()).toContain('No technical responsibilities are currently assigned')
    expect(
      fetcher.mock.calls.some(
        ([url, options]) =>
          url === '/api/application-domains/10/custodians/20' && options.method === 'DELETE',
      ),
    ).toBe(true)
    wrapper.unmount()
  })

  it('gives readers contact visibility without assignment controls', async () => {
    // Custody does not confer permission to assign additional technical contacts.
    contacts.permissions.can_manage_custodians = false
    const wrapper = panel()
    expect(wrapper.find('.custodians-header button').exists()).toBe(false)
    expect(wrapper.find('tbody button').exists()).toBe(false)
    expect(wrapper.text()).toContain('Bob Custodian')
    await wrapper.setProps({ loading: true })
    expect(wrapper.get('[role="status"]').text()).toContain('Loading technical responsibilities')
    await wrapper.setProps({ loading: false, loadError: true })
    await wrapper.get('[role="alert"] button').trigger('click')
    expect(wrapper.emitted('retry')).toHaveLength(1)
    wrapper.unmount()
  })

  it('retries contacts independently and exposes shareable responsibility navigation', async () => {
    // A contact failure leaves the resolved domain and its overview accessible.
    failContacts = true
    const wrapper = mount(ApplicationDomainDetail, {
      props: { domainId: 10, activeTab: 'custodians' },
    })
    await flushPromises()
    expect(wrapper.get('h1').text()).toBe('Insurance')
    expect(wrapper.get('[role="alert"]').text()).toContain('could not be loaded')
    failContacts = false
    await wrapper.get('[role="alert"] button').trigger('click')
    await flushPromises()
    expect(wrapper.get('tbody').text()).toContain('Bob Custodian')
    await wrapper
      .get('.application-domain-sections a[href="#application-domains/10"]')
      .trigger('click')
    expect(wrapper.emitted('navigate')).toEqual([['application-domains/10']])
    expect(
      fetcher.mock.calls.filter(([url]) => url === '/api/application-domains/10'),
    ).toHaveLength(1)
    wrapper.unmount()
  })
})
