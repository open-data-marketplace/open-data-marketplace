import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type {
  DomainStewardAssignment,
  DomainStewardPerson,
  DomainStewards,
} from '../../services/domains'
import DomainStewardsPanel from './DomainStewardsPanel.vue'

const owner: DomainStewardPerson = {
  id: 1,
  display_name: 'Domain Owner',
  email: 'owner@example.test',
}

const leadAssignment: DomainStewardAssignment = {
  id: 2,
  role: 'LEAD_DATA_STEWARD',
  created_at: '2026-10-01T00:00:00Z',
  user: { id: 2, display_name: 'Lead Steward', email: 'lead@example.test' },
}

const stewardAssignment: DomainStewardAssignment = {
  id: 3,
  role: 'DATA_STEWARD',
  created_at: '2026-10-02T00:00:00Z',
  user: { id: 3, display_name: 'Data Steward', email: 'steward@example.test' },
}

const originalShowModal = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'showModal')
const originalClose = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'close')

function makeData(
  canManageStewards = true,
  assignments: DomainStewardAssignment[] = [leadAssignment, stewardAssignment],
): DomainStewards {
  return {
    domain_owner: owner,
    assignments,
    permissions: { can_manage_stewards: canManageStewards },
  }
}

function response(data: unknown, status = 200) {
  return new Response(status === 204 ? null : JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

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
  vi.unstubAllGlobals()
})

describe('DomainStewardsPanel', () => {
  it('keeps the owner visible and hides management controls from read-only users', () => {
    const wrapper = mount(DomainStewardsPanel, {
      props: {
        domainId: 7,
        domainName: 'Risk',
        data: makeData(false),
        loading: false,
        loadError: false,
      },
    })

    expect(wrapper.text()).toContain('Domain Owner')
    expect(wrapper.text()).toContain('Domain owner')
    expect(wrapper.find('.steward-owner-lock').text()).toBe('Owner')
    expect(wrapper.find('.domain-stewards__add').exists()).toBe(false)
    expect(wrapper.findAll('.steward-remove-button')).toHaveLength(0)
    expect(wrapper.get('.stewards-pagination__current').text()).toBe('1')
    expect(
      wrapper.get('.stewards-pagination button[aria-label="Previous page"]').attributes('disabled'),
    ).toBeDefined()
    expect(
      wrapper.get('.stewards-pagination button[aria-label="Next page"]').attributes('disabled'),
    ).toBeDefined()
    expect(wrapper.get('#domain-stewards-search').attributes('placeholder')).toBe(
      'Search by name or email...',
    )
  })

  it('filters by user email and stewardship role', async () => {
    const wrapper = mount(DomainStewardsPanel, {
      props: {
        domainId: 7,
        domainName: 'Risk',
        data: makeData(),
        loading: false,
        loadError: false,
      },
    })

    await wrapper.get('#domain-stewards-search').setValue('lead@example.test')
    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.text()).toContain('Lead Steward')

    await wrapper.get('#domain-stewards-search').setValue('')
    await wrapper.get('#domain-stewards-role').trigger('click')
    const leadOption = [...document.querySelectorAll('.app-select__option')].find(
      (option) => option.textContent?.trim() === 'Lead data steward',
    )
    expect(leadOption).toBeDefined()
    leadOption?.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await flushPromises()

    expect(wrapper.findAll('tbody tr')).toHaveLength(1)
    expect(wrapper.text()).toContain('Lead Steward')
    expect(wrapper.text()).not.toContain('Data Steward')
  })

  it('adds a selected user with a role and updates the assignment list', async () => {
    const createdAssignment: DomainStewardAssignment = {
      id: 4,
      role: 'DATA_STEWARD',
      created_at: '2026-10-03T00:00:00Z',
      user: { id: 4, display_name: 'New Steward', email: 'new@example.test' },
    }
    const fetch = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), 'http://localhost')
      if (url.pathname.endsWith('/candidates')) {
        return Promise.resolve(response([createdAssignment.user]))
      }
      if (init?.method === 'POST') return Promise.resolve(response(createdAssignment, 201))
      throw new Error(`Unexpected request ${url.pathname}`)
    })
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(DomainStewardsPanel, {
      props: {
        domainId: 7,
        domainName: 'Risk',
        data: makeData(true, []),
        loading: false,
        loadError: false,
      },
    })

    await wrapper.get('.domain-stewards__add').trigger('click')
    await flushPromises()
    const userSearch = wrapper.get('#steward-person')
    await userSearch.trigger('keydown', { key: 'ArrowDown' })
    await userSearch.trigger('keydown', { key: 'Enter' })
    const role = wrapper.get('#steward-role')
    await role.trigger('keydown', { key: 'ArrowDown' })
    await role.trigger('keydown', { key: 'ArrowDown' })
    await role.trigger('keydown', { key: 'ArrowDown' })
    await role.trigger('keydown', { key: 'Enter' })
    await wrapper.get('.steward-dialog__form').trigger('submit')
    await flushPromises()

    expect(fetch.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(true)
    expect(wrapper.emitted('update:data')?.[0][0]).toMatchObject({
      assignments: [createdAssignment],
    })
    expect(wrapper.text()).toContain('New Steward was added as Data steward.')
  })

  it('waits for confirmation before removing and updates the assignment list', async () => {
    const fetch = vi.fn((_input: RequestInfo | URL, init?: RequestInit) => {
      expect(init?.method).toBe('DELETE')
      return Promise.resolve(response(undefined, 204))
    })
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(DomainStewardsPanel, {
      props: {
        domainId: 7,
        domainName: 'Risk',
        data: makeData(true, [stewardAssignment]),
        loading: false,
        loadError: false,
      },
    })

    await wrapper.get('.steward-remove-button').trigger('click')
    await flushPromises()
    expect(wrapper.get('.steward-dialog').text()).toContain(
      'Data Steward will no longer be assigned as Data steward for Risk.',
    )
    expect(fetch).not.toHaveBeenCalled()

    await wrapper.get('.steward-dialog__danger').trigger('click')
    await flushPromises()

    expect(fetch).toHaveBeenCalledWith(
      '/api/domains/7/stewards/3',
      expect.objectContaining({ method: 'DELETE' }),
    )
    expect(wrapper.emitted('update:data')?.[0][0]).toMatchObject({ assignments: [] })
    expect(wrapper.text()).toContain('Data Steward was removed from Risk.')
  })

  it('shows loading and retryable error states', async () => {
    const loading = mount(DomainStewardsPanel, {
      props: { domainId: 7, domainName: 'Risk', data: null, loading: true, loadError: false },
    })
    expect(loading.findAll('.stewards-loading__row')).toHaveLength(4)

    const failed = mount(DomainStewardsPanel, {
      props: { domainId: 7, domainName: 'Risk', data: null, loading: false, loadError: true },
    })
    await failed.get('.stewards-error button').trigger('click')
    expect(failed.emitted('retry')).toHaveLength(1)
  })

  it('reports missing form selections without sending a request', async () => {
    const fetch = vi.fn((_input: RequestInfo | URL, _init?: RequestInit) =>
      Promise.resolve(response([])),
    )
    vi.stubGlobal('fetch', fetch)
    const wrapper = mount(DomainStewardsPanel, {
      props: {
        domainId: 7,
        domainName: 'Risk',
        data: makeData(true, []),
        loading: false,
        loadError: false,
      },
    })

    await wrapper.get('.domain-stewards__add').trigger('click')
    await flushPromises()
    await wrapper.get('.steward-dialog__form').trigger('submit')

    expect(wrapper.get('.steward-dialog__error').text()).toContain('Choose a user and a role')
    expect(fetch.mock.calls.some(([, init]) => init?.method === 'POST')).toBe(false)
  })
})
