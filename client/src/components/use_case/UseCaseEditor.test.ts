import { directoryResponse } from '../../testUtils'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { chooseSelectOption } from '../../testUtils'
import CreateUseCasePage from './CreateUseCasePage.vue'
import EditUseCasePage from './EditUseCasePage.vue'
import { getEffectiveCapabilities } from '../../services/authorization'

const currentUser = {
  id: 1,
  username: 'alice',
  firstname: 'Alice',
  lastname: 'Example',
  email: 'alice@example.com',
  is_disabled: false,
  roles_and_responsibilities: [],
  role: 'guest' as const,
}
const useCase = {
  id: 7,
  name: 'Claims fraud detection',
  description: 'Detect fraudulent claims earlier.',
  business_objective: 'Reduce fraudulent payouts.',
  type: 'defensive' as const,
  use_case_owner_id: 1,
  domain_id: 10,
  status: 'active' as const,
  created_at: '2026-01-12T09:00:00',
  updated_at: '2026-10-02T09:00:00',
}
const domains = [
  { id: 10, name: 'Finance', description: 'Finance data', functional_owner_id: 1 },
  { id: 11, name: 'Risk', description: 'Risk data', functional_owner_id: 2 },
]
const users = [currentUser, { ...currentUser, id: 2, username: 'bob', firstname: 'Bob' }]

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

// Routes lookups by URL and records use case requests in order.
function stubApi(...useCaseResponses: Response[]) {
  const useCaseCalls: [string, RequestInit | undefined][] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input)
    if (path.includes('/use-cases/strategic-drivers')) return jsonResponse([])
    if (path.startsWith('/api/domains?')) return jsonResponse(domains)
    const directory = directoryResponse(path, users)
    if (directory) return directory
    useCaseCalls.push([path, init])
    const response = useCaseResponses.shift()
    if (!response) throw new Error(`Unexpected request: ${path}`)
    return response
  })
  vi.stubGlobal('fetch', fetchMock)
  return { fetchMock, useCaseCalls }
}

afterEach(() => {
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

describe('CreateUseCasePage', () => {
  it('starts empty, validates required fields and creates the use case', async () => {
    const { useCaseCalls } = stubApi(jsonResponse({ ...useCase, id: 8 }, 201))
    const wrapper = mount(CreateUseCasePage, { props: { currentUser }, attachTo: document.body })
    await flushPromises()

    expect(wrapper.get('h1').text()).toBe('Create a use case')
    expect(wrapper.text()).toContain('From data to business value')
    expect(wrapper.text()).toContain('A good use case')
    expect((wrapper.get('#use-case-name').element as HTMLInputElement).value).toBe('')
    expect((wrapper.get('#use-case-description').element as HTMLTextAreaElement).value).toBe('')
    expect(wrapper.get('#use-case-owner').text()).toContain('alice')
    expect(wrapper.get('#use-case-status').text()).toContain('Proposed')
    expect(wrapper.get('#use-case-type').text()).toContain('Offensive')

    await wrapper.get('form').trigger('submit')
    expect(wrapper.text()).toContain('Enter a use case name.')
    expect(wrapper.text()).toContain('Enter a description.')
    expect(wrapper.text()).toContain('Enter a business objective.')
    expect(wrapper.text()).toContain('Select a data domain.')
    expect(wrapper.find('#use-case-expected-value').exists()).toBe(false)
    expect(useCaseCalls).toHaveLength(0)

    await wrapper.get('#use-case-name').setValue(' Claims fraud detection ')
    await wrapper.get('#use-case-description').setValue('Detect fraudulent claims earlier.')
    await wrapper.get('#use-case-business-objective').setValue('Reduce fraudulent payouts.')
    await chooseSelectOption(wrapper, 'use-case-domain', 'Finance')
    await chooseSelectOption(wrapper, 'use-case-status', 'Active')
    await chooseSelectOption(wrapper, 'use-case-type', 'Defensive')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(useCaseCalls[0][0]).toBe('/api/use-cases')
    expect(useCaseCalls[0][1]).toMatchObject({ method: 'POST' })
    expect(JSON.parse(String(useCaseCalls[0][1]?.body))).toEqual({
      name: 'Claims fraud detection',
      description: 'Detect fraudulent claims earlier.',
      business_objective: 'Reduce fraudulent payouts.',
      type: 'defensive',
      use_case_owner_id: 1,
      domain_id: 10,
      status: 'active',
      strategic_importance: null,
      strategic_drivers: [],
      strategic_justification: null,
    })
    expect(wrapper.emitted('created')).toEqual([[8]])
  })

  it('emits cancel', async () => {
    stubApi()
    const wrapper = mount(CreateUseCasePage, { props: { currentUser } })
    await flushPromises()

    await wrapper.get('.secondary-button').trigger('click')

    expect(wrapper.emitted('cancel')).toHaveLength(1)
  })

  it('does not show the form to guests', async () => {
    vi.mocked(getEffectiveCapabilities).mockImplementation(async (resourceType) => ({
      resource_type: resourceType,
      create: false,
    }))
    stubApi()
    const wrapper = mount(CreateUseCasePage, {
      props: { currentUser: { ...currentUser, id: 3, role: 'guest' } },
    })
    await flushPromises()

    expect(wrapper.find('form').exists()).toBe(false)
    expect(wrapper.text()).toContain(
      'An administrator or a user with a responsibility in this domain can create use cases.',
    )
  })

  it('lets a guest with a domain responsibility create use cases only in that domain', async () => {
    vi.mocked(getEffectiveCapabilities).mockImplementation(async (resourceType, context) => ({
      resource_type: resourceType,
      create: context?.domainId === 11,
    }))
    const steward = {
      ...currentUser,
      id: 3,
      is_disabled: false,
      roles_and_responsibilities: [
        {
          id: 1,
          role: 'steward' as const,
          role_label: 'Steward',
          description: 'Responsible for data stewardship within the domain.',
          domain: { id: 11, name: 'Risk' },
        },
      ],
    }
    const { useCaseCalls } = stubApi(jsonResponse({ ...useCase, id: 8, domain_id: 11 }, 201))
    const wrapper = mount(CreateUseCasePage, {
      props: { currentUser: steward },
      attachTo: document.body,
    })
    await flushPromises()

    expect(wrapper.find('form').exists()).toBe(true)
    await wrapper.get('#use-case-domain[role="combobox"]').trigger('click')
    await flushPromises()
    const options = [
      ...document.querySelectorAll<HTMLElement>('#use-case-domain-listbox [role="option"]'),
    ]
    expect(
      options.map((option) =>
        option.querySelector('.app-select__option-label')?.textContent?.trim(),
      ),
    ).toEqual(['Risk'])
    options[0].click()
    await flushPromises()

    await wrapper.get('#use-case-name').setValue('Risk use case')
    await wrapper.get('#use-case-description').setValue('Use Risk data.')
    await wrapper.get('#use-case-business-objective').setValue('Improve risk decisions.')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(JSON.parse(String(useCaseCalls[0][1]?.body))).toMatchObject({ domain_id: 11 })
    expect(wrapper.emitted('created')).toEqual([[8]])
  })
})

describe('EditUseCasePage', () => {
  it('loads existing values, shows real metadata and saves changes', async () => {
    const { useCaseCalls } = stubApi(
      jsonResponse(useCase),
      jsonResponse({ ...useCase, name: 'Fraud detection' }),
    )
    const wrapper = mount(EditUseCasePage, {
      props: { useCaseId: 7, currentUser },
      attachTo: document.body,
    })
    await flushPromises()

    expect(useCaseCalls[0][0]).toBe('/api/use-cases/7')
    expect(useCaseCalls[0][1]).toMatchObject({ method: 'GET' })
    expect(wrapper.get('h1').text()).toBe('Claims fraud detection')
    expect(wrapper.get('[aria-label="Breadcrumb"]').text()).toContain('Claims fraud detection')
    expect((wrapper.get('#use-case-name').element as HTMLInputElement).value).toBe(
      'Claims fraud detection',
    )
    expect((wrapper.get('#use-case-description').element as HTMLTextAreaElement).value).toBe(
      'Detect fraudulent claims earlier.',
    )
    expect((wrapper.get('#use-case-business-objective').element as HTMLTextAreaElement).value).toBe(
      'Reduce fraudulent payouts.',
    )
    expect(wrapper.get('#use-case-domain').text()).toContain('Finance')
    expect(wrapper.get('#use-case-status').text()).toContain('Active')
    const information = wrapper.get('.use-case-information').text()
    expect(information).toContain('12 Jan 2026')
    expect(information).toContain('02 Oct 2026')
    expect(wrapper.text()).toContain('From data to business value')

    await wrapper.get('#use-case-name').setValue('Fraud detection')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(useCaseCalls[1][0]).toBe('/api/use-cases/7')
    expect(useCaseCalls[1][1]).toMatchObject({ method: 'PUT' })
    expect(JSON.parse(String(useCaseCalls[1][1]?.body))).toEqual({
      name: 'Fraud detection',
      description: 'Detect fraudulent claims earlier.',
      business_objective: 'Reduce fraudulent payouts.',
      type: 'defensive',
      use_case_owner_id: 1,
      domain_id: 10,
      status: 'active',
      strategic_importance: null,
      strategic_drivers: [],
      strategic_justification: null,
    })
    expect(wrapper.emitted('saved')).toHaveLength(1)
  })

  it('shows a save error without emitting saved', async () => {
    stubApi(jsonResponse(useCase), jsonResponse({ detail: 'Use case could not be saved' }, 409))
    const wrapper = mount(EditUseCasePage, { props: { useCaseId: 7, currentUser } })
    await flushPromises()

    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(wrapper.get('[role="alert"]').text()).toBe(
      'Use case could not be saved. Please try again.',
    )
    expect(wrapper.emitted('saved')).toBeUndefined()
  })
})
