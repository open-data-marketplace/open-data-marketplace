import { resolveUnsavedDecision, unsavedDecision } from '../../composables/useUnsavedChanges'
import { agentAvailabilityKey } from '../../composables/useAgentAvailability'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import UseCaseForm from './UseCaseForm.vue'
import type { UseCaseWrite } from '../../services/useCases'

const draft = {
  name: 'Customer retention',
  description: 'Understand cancellations.',
  business_objective: 'Prioritise outreach.',
}
const wrappers: ReturnType<typeof mount>[] = []

beforeEach(() => {
  // Native browser dialogs are represented explicitly in jsdom; browser tests exercise actual focus trapping.
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    writable: true,
    value: function (this: HTMLDialogElement) {
      this.open = true
    },
  })
  Object.defineProperty(HTMLDialogElement.prototype, 'close', {
    configurable: true,
    writable: true,
    value: function (this: HTMLDialogElement) {
      this.open = false
    },
  })
  vi.spyOn(HTMLDialogElement.prototype, 'showModal').mockImplementation(function (
    this: HTMLDialogElement,
  ) {
    this.open = true
  })
  vi.spyOn(HTMLDialogElement.prototype, 'close').mockImplementation(function (
    this: HTMLDialogElement,
  ) {
    this.open = false
  })
})
afterEach(() => {
  wrappers.forEach((w) => w.unmount())
  wrappers.length = 0
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

function setup(
  response: () => Promise<Response> = async () => Response.json(draft),
  available = true,
) {
  // Test the complete unsaved form so governance selections cannot change during generation.
  const fetch = vi.fn((_input: RequestInfo | URL, _init?: RequestInit) => response())
  vi.stubGlobal('fetch', (input: RequestInfo | URL, init?: RequestInit) =>
    String(input).includes('/use-cases/strategic-drivers')
      ? Promise.resolve(Response.json([]))
      : fetch(input, init),
  )
  const value = ref<UseCaseWrite>({
    name: '',
    description: '',
    business_objective: '',
    domain_id: 10,
    use_case_owner_id: 7,
    status: 'proposed',
    type: 'defensive',
  })
  const wrapper = mount(UseCaseForm, {
    global: { provide: { [agentAvailabilityKey as symbol]: ref(available) } },
    attachTo: document.body,
    props: {
      modelValue: value.value,
      'onUpdate:modelValue': (v: UseCaseWrite) => {
        value.value = v
      },
      domains: [
        { id: 10, name: 'Customer', description: '', functional_owner_id: 7, icon: 'users' },
      ],
      users: [
        {
          id: 7,
          username: 'alex',
          firstname: 'Alex',
          lastname: 'Example',
        },
      ],
      canEditOwner: true,
      saving: false,
      lastUpdated: '',
      mode: 'create',
    },
  })
  wrappers.push(wrapper)
  return { wrapper, value, fetch }
}
async function openAndType(
  wrapper: ReturnType<typeof mount>,
  text = 'Customer retention meeting notes',
) {
  // The author provides context only after deliberately opening the dialog.
  await wrapper.get('.use-case-context-trigger').trigger('click')
  await flushPromises()
  const editor = wrapper.get('[role="textbox"]')
  editor.element.textContent = text
  await editor.trigger('input')
}

it('validates context then fills fields only when the dialog closes', async () => {
  const { wrapper, value, fetch } = setup()
  await openAndType(wrapper)
  await wrapper.get('.context-dialog__footer .button-primary').trigger('click')
  await flushPromises()
  expect(value.value.name).toBe('')
  expect(wrapper.get('[role="status"]').text()).toContain('Context validated')
  await wrapper.get('.context-dialog__footer .button-secondary').trigger('click')
  await flushPromises()
  expect(value.value).toEqual({
    ...draft,
    domain_id: 10,
    use_case_owner_id: 7,
    type: 'defensive',
    status: 'proposed',
    strategic_importance: null,
    strategic_drivers: [],
    strategic_justification: null,
  })
  expect(fetch).toHaveBeenCalledWith(
    '/api/use-cases/validate-context',
    expect.objectContaining({
      method: 'POST',
      body: JSON.stringify({ context: 'Customer retention meeting notes', domain_id: 10 }),
    }),
  )
  expect(fetch).toHaveBeenCalledTimes(1)
})

it('closing unvalidated context preserves existing draft and restores focus', async () => {
  const { wrapper, value, fetch } = setup()
  value.value.name = 'My existing draft'
  await openAndType(wrapper)
  await wrapper.get('[aria-label="Close context dialog"]').trigger('click')
  await flushPromises()
  expect(value.value.name).toBe('My existing draft')
  expect(fetch).not.toHaveBeenCalled()
  expect(unsavedDecision.value).not.toBeNull()
  resolveUnsavedDecision(false)
  await flushPromises()
  expect(wrapper.get('[role="textbox"]').text()).toContain('Customer retention meeting notes')
})

it('editing validated context invalidates the result and prevents accidental replacement', async () => {
  const { wrapper, value } = setup()
  await openAndType(wrapper)
  await wrapper.get('.context-dialog__footer .button-primary').trigger('click')
  await flushPromises()
  wrapper.get('[role="textbox"]').element.textContent = 'Changed context'
  await wrapper.get('[role="textbox"]').trigger('input')
  await wrapper.get('.context-dialog__footer .button-secondary').trigger('click')
  expect(value.value.name).toBe('')
})

it('keeps provider errors in the dialog without changing the form', async () => {
  const { wrapper, value } = setup(async () =>
    Response.json({ detail: 'Context validation is unavailable.' }, { status: 503 }),
  )
  await openAndType(wrapper)
  await wrapper.get('.context-dialog__footer .button-primary').trigger('click')
  await flushPromises()
  expect(wrapper.get('[role="alert"]').text()).toContain('unavailable')
  expect(value.value.name).toBe('')
})

it('blocks blank, oversized and duplicate validation and aborts when closed', async () => {
  let finish: ((response: Response) => void) | undefined
  const { wrapper, fetch, value } = setup(
    () =>
      new Promise((resolve) => {
        finish = resolve
      }),
  )
  await openAndType(wrapper, ' ')
  const button = wrapper.get('.context-dialog__footer .button-primary')
  expect(button.attributes('disabled')).toBeDefined()
  wrapper.get('[role="textbox"]').element.textContent = 'x'.repeat(20001)
  await wrapper.get('[role="textbox"]').trigger('input')
  expect(button.attributes('disabled')).toBeDefined()
  wrapper.get('[role="textbox"]').element.textContent = 'Valid notes'
  await wrapper.get('[role="textbox"]').trigger('input')
  await button.trigger('click')
  await button.trigger('click')
  expect(fetch).toHaveBeenCalledTimes(1)
  const init = fetch.mock.calls[0]?.[1]
  await wrapper.get('[aria-label="Close context dialog"]').trigger('click')
  expect(init?.signal?.aborted).toBe(false)
  resolveUnsavedDecision(true)
  await flushPromises()
  expect(init?.signal?.aborted).toBe(true)
  finish?.(Response.json(draft))
  await flushPromises()
  expect(value.value.name).toBe('')
})

it('retains safe rich text while discarding scripts, event handlers and embedded resources', async () => {
  const { wrapper } = setup()
  await openAndType(wrapper, '')
  await wrapper.get('[role="textbox"]').trigger('paste', {
    clipboardData: {
      getData: (type: string) =>
        type === 'text/html'
          ? '<p onclick="alert(1)"><strong>Retention</strong></p><script>alert(1)</script><img src="bad" onerror="alert(1)"><ul><li>Improve outreach</li></ul>'
          : '',
    },
  })
  const editor = wrapper.get('[role="textbox"]')
  expect(editor.find('strong').text()).toBe('Retention')
  expect(editor.find('li').text()).toBe('Improve outreach')
  expect(editor.find('script').exists()).toBe(false)
  expect(editor.find('img').exists()).toBe(false)
  expect(editor.find('[onclick]').exists()).toBe(false)
})

it('can draft before a Data Domain is selected', async () => {
  // Authors may start from notes and choose the governance context later.
  const { wrapper, fetch, value } = setup()
  await wrapper.setProps({ modelValue: { ...value.value, domain_id: 0 } })
  await openAndType(wrapper)
  await wrapper.get('.context-dialog__footer .button-primary').trigger('click')
  await flushPromises()
  expect(fetch.mock.calls[0]?.[1]?.body).toBe(
    JSON.stringify({ context: 'Customer retention meeting notes', domain_id: null }),
  )
})

it('invalidates a validated draft when the selected Data Domain changes', async () => {
  // A draft grounded in the previous domain requires a fresh review for the new domain.
  const { wrapper, value } = setup()
  await openAndType(wrapper)
  await wrapper.get('.context-dialog__footer .button-primary').trigger('click')
  await flushPromises()
  await wrapper.setProps({ modelValue: { ...value.value, domain_id: 11 } })
  await wrapper.get('.context-dialog__footer .button-secondary').trigger('click')
  expect(value.value.name).toBe('')
})

it('keeps manual use case creation available without context generation', async () => {
  // The unsaved form remains usable when the provider is not configured.
  const { wrapper } = setup(undefined, false)
  expect(wrapper.find('.use-case-context-trigger').exists()).toBe(false)
  expect(wrapper.findComponent({ name: 'UseCaseContextDialog' }).exists()).toBe(false)
  expect(wrapper.find('#use-case-name').exists()).toBe(true)
})

it('fills supported strategic suggestions without saving or trusting extra governance fields', async () => {
  // Suggested strategy is editable; generated identities and lifecycle changes never enter the form.
  const strategy = {
    strategic_importance: 'high' as const,
    strategic_drivers: ['risk_management' as const],
    strategic_justification: 'Supports enterprise risk reduction.',
  }
  const { wrapper, value } = setup(async () =>
    Response.json({ ...draft, ...strategy, status: 'active', strategic_assessed_by_user_id: 99 }),
  )
  await openAndType(wrapper)
  await wrapper.get('.context-dialog__footer .button-primary').trigger('click')
  await flushPromises()
  expect(value.value.strategic_importance).toBeUndefined()
  await wrapper.get('.context-dialog__footer .button-secondary').trigger('click')
  await flushPromises()
  expect(value.value).toMatchObject(strategy)
  expect(value.value.status).toBe('proposed')
  expect(value.value).not.toHaveProperty('strategic_assessed_by_user_id')
  expect(wrapper.emitted('submit')).toBeUndefined()
})

it('preserves manually selected strategic fields when applying another generated draft', async () => {
  // A regeneration must not replace a classification the author has already considered.
  const { wrapper, value } = setup(async () =>
    Response.json({
      ...draft,
      strategic_importance: 'critical',
      strategic_drivers: ['regulatory_compliance'],
      strategic_justification: 'Generated advice.',
    }),
  )
  const manual = {
    strategic_importance: 'medium' as const,
    strategic_drivers: ['customer_experience' as const],
    strategic_justification: 'Author assessment.',
  }
  await wrapper.setProps({ modelValue: { ...value.value, ...manual } })
  await openAndType(wrapper)
  await wrapper.get('.context-dialog__footer .button-primary').trigger('click')
  await flushPromises()
  await wrapper.get('.context-dialog__footer .button-secondary').trigger('click')
  await flushPromises()
  expect(value.value).toMatchObject({ ...draft, ...manual })
  expect(wrapper.text()).toContain('existing strategic selections were preserved')
})
