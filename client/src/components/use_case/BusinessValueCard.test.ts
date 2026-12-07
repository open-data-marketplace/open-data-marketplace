import { ref } from 'vue'
import { agentAvailabilityKey } from '../../composables/useAgentAvailability'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import BusinessValueCard from './BusinessValueCard.vue'
import BusinessValueDialog from './BusinessValueDialog.vue'
import { getEffectiveCapabilities } from '../../services/authorization'
import { formatBenefitEstimate } from './businessValuePresentation'
import type { BusinessValueResponse } from '../../services/businessValues'

const benefit: BusinessValueResponse = {
  id: 1,
  use_case_id: 42,
  name: 'IT cost reduction',
  value_type: 'QUANTITATIVE',
  category: 'COST_REDUCTION',
  estimated_value: '350000.00',
  unit: 'EUR',
  frequency: 'RECURRING',
  recurrence_period: 'YEARLY',
  impact: 'HIGH',
  description: 'Avoid duplicated licensing costs.',
  source: 'MANUAL',
  row_version: 1,
  created_at: '2026-10-01T10:00:00',
  updated_at: '2026-10-01T10:00:00',
}
let wrapper: VueWrapper | undefined
beforeEach(() => {
  // Supply native modal behavior in jsdom; rendered keyboard containment is checked in Playwright.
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
})
afterEach(() => {
  wrapper?.unmount()
  wrapper = undefined
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

function setup(
  options: {
    available?: boolean
    empty?: boolean
    failList?: boolean
    failSave?: boolean
    delayedAi?: boolean
    failAi?: boolean
  } = {},
) {
  // Exercise actual typed services and HTTP payloads while isolating persistence and LLM calls.
  let records: BusinessValueResponse[] = options.empty ? [] : [benefit]
  const writes: {
    method: string
    body: Record<string, unknown> | null
    headers: Record<string, string>
  }[] = []
  let resolveAi: (response: Response) => void = () => {}
  const proposal = {
    ...benefit,
    name: 'Migration cost avoidance',
    estimated_value: '90000.25',
    frequency: 'ONE_OFF',
    recurrence_period: null,
    source: 'AI_GENERATED',
  }
  const fetch = vi.fn((input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
    const path = String(input)
    const method = init?.method ?? 'GET'
    if (path.endsWith('/suggest')) {
      if (options.failAi)
        return Promise.resolve(
          Response.json({ detail: 'Suggestions are unavailable. Please retry.' }, { status: 503 }),
        )
      if (options.delayedAi)
        return new Promise<Response>((resolve) => {
          resolveAi = resolve
        })
      return Promise.resolve(Response.json({ suggestions: [proposal] }))
    }
    if (method === 'GET')
      return Promise.resolve(
        options.failList
          ? Response.json({ detail: 'Benefits unavailable.' }, { status: 503 })
          : Response.json(records),
      )
    const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : null
    writes.push({ method, body, headers: init?.headers as Record<string, string> })
    if (options.failSave)
      return Promise.resolve(
        Response.json({ detail: 'Benefit was changed by someone else.' }, { status: 412 }),
      )
    if (method === 'DELETE') {
      records = []
      return Promise.resolve(new Response(null, { status: 204 }))
    }
    const saved = {
      ...benefit,
      ...body,
      id: method === 'POST' ? 2 : 1,
      row_version: method === 'POST' ? 1 : 2,
    }
    records = method === 'POST' ? [...records, saved] : [saved]
    return Promise.resolve(Response.json(saved))
  })
  vi.stubGlobal('fetch', fetch)
  wrapper = mount(BusinessValueCard, {
    global: { provide: { [agentAvailabilityKey as symbol]: ref(options.available ?? true) } },
    props: { useCaseId: 42 },
    attachTo: document.body,
  })
  return {
    fetch,
    writes,
    resolveAi: () => resolveAi(Response.json({ suggestions: [proposal] })),
    proposal,
  }
}
async function open(label = 'Add value') {
  // Open through the public card action so focus and dialog state are exercised together.
  await flushPromises()
  await wrapper!
    .findAll('button')
    .find((button) => button.text().includes(label))!
    .trigger('click')
  await flushPromises()
  return wrapper!.getComponent(BusinessValueDialog)
}

it('renders saved quantitative and qualitative benefits using precise amounts', async () => {
  setup()
  await flushPromises()
  expect(wrapper!.text()).toContain('€350K/year')
  expect(wrapper!.text()).toContain('IT cost reduction')
  expect(
    formatBenefitEstimate({
      ...benefit,
      value_type: 'QUALITATIVE',
      estimated_value: null,
      unit: null,
    }),
  ).toBe('Qualitative')
  expect(
    formatBenefitEstimate({
      ...benefit,
      estimated_value: '90000.00',
      frequency: 'ONE_OFF',
      recurrence_period: null,
    }),
  ).toBe('€90K (one-off)')
  expect(formatBenefitEstimate({ ...benefit, estimated_value: '9999999999999999.99' }, false)).toBe(
    '€9,999,999,999,999,999.99',
  )
})

it('opens, closes and focuses the AI prompt without invoking AI automatically', async () => {
  const { fetch } = setup()
  const dialog = await open('Propose with AI')
  expect(dialog.get<HTMLDialogElement>('dialog').element.open).toBe(true)
  expect(document.activeElement).toBe(dialog.get('#bv-ai-prompt').element)
  expect(fetch.mock.calls.some(([path]) => String(path).endsWith('/suggest'))).toBe(false)
  await dialog.get('[aria-label="Close Business value"]').trigger('click')
  await flushPromises()
  expect(wrapper!.find('dialog').exists()).toBe(false)
})

it('creates a qualitative one-off benefit with hidden fields explicitly null', async () => {
  const { writes } = setup({ empty: true })
  const dialog = await open()
  await dialog.get('#bv-name').setValue('Better operational decisions')
  await dialog.get('input[name="bv-type"][value="QUALITATIVE"]').setValue(true)
  expect(dialog.find('#bv-estimated-value').exists()).toBe(false)
  expect(dialog.find('#bv-unit').exists()).toBe(false)
  expect(dialog.find('#bv-period').exists()).toBe(false)
  await dialog.get('form').trigger('submit')
  await flushPromises()
  expect(writes[0]).toMatchObject({
    method: 'POST',
    body: {
      value_type: 'QUALITATIVE',
      estimated_value: null,
      unit: null,
      recurrence_period: null,
      source: 'MANUAL',
    },
  })
  expect(wrapper!.text()).toContain('Better operational decisions')
})

it('validates required and decimal fields before making a create request', async () => {
  const { writes } = setup()
  const dialog = await open()
  await dialog.get('form').trigger('submit')
  expect(dialog.text()).toContain('Enter a benefit name.')
  expect(dialog.text()).toContain('Enter a non-negative amount')
  await dialog.get('#bv-name').setValue('Time saved')
  for (const invalid of ['-1', '1.234', '1e3', '10000000000000000']) {
    await dialog.get('#bv-estimated-value').setValue(invalid)
    await dialog.get('form').trigger('submit')
  }
  expect(writes).toHaveLength(0)
})

it('edits a saved benefit with its version and preserves the full decimal string', async () => {
  const { writes } = setup()
  const dialog = await open()
  await dialog.get('[aria-label="Edit IT cost reduction"]').trigger('click')
  expect(dialog.get<HTMLInputElement>('#bv-estimated-value').element.value).toBe('350000.00')
  expect(dialog.find('#bv-period').exists()).toBe(true)
  await dialog.get('#bv-estimated-value').setValue('9999999999999999.99')
  await dialog.get('form').trigger('submit')
  await flushPromises()
  expect(writes[0].body?.estimated_value).toBe('9999999999999999.99')
  expect(writes[0].headers['If-Match']).toBe('"1"')
  expect(dialog.text()).toContain('Benefit saved.')
})

it('confirms deletion inside the same modal and sends the reviewed version', async () => {
  const { writes } = setup()
  const dialog = await open()
  await dialog.get('[aria-label="Delete IT cost reduction"]').trigger('click')
  expect(writes).toHaveLength(0)
  expect(dialog.findAll('dialog')).toHaveLength(1)
  const confirmation = dialog.get('[aria-label="Confirm benefit deletion"]')
  await confirmation
    .findAll('button')
    .find((button) => button.text() === 'Delete benefit')!
    .trigger('click')
  await flushPromises()
  expect(writes[0]).toMatchObject({ method: 'DELETE', headers: { 'If-Match': '"1"' } })
  expect(dialog.text()).toContain('Current benefits (0)')
})

it('shows AI loading and prefills a selected proposal without saving until explicitly submitted', async () => {
  const { fetch, writes, resolveAi } = setup({ delayedAi: true })
  const dialog = await open('Propose with AI')
  await dialog.get('#bv-ai-prompt').setValue('Suggest distinct migration benefits')
  await dialog
    .findAll('button')
    .find((button) => button.text().includes('Suggest with AI'))!
    .trigger('click')
  expect(dialog.text()).toContain('Suggesting…')
  expect(writes).toHaveLength(0)
  resolveAi()
  await flushPromises()
  await dialog.get('.bv-proposal').trigger('click')
  expect(dialog.get<HTMLInputElement>('#bv-name').element.value).toBe('Migration cost avoidance')
  expect(dialog.get<HTMLInputElement>('#bv-estimated-value').element.value).toBe('90000.25')
  expect(writes).toHaveLength(0)
  expect(fetch.mock.calls.find(([path]) => String(path).endsWith('/suggest'))?.[1]?.body).toBe(
    JSON.stringify({ prompt: 'Suggest distinct migration benefits' }),
  )
  await dialog.get('form').trigger('submit')
  await flushPromises()
  expect(writes[0].body?.source).toBe('AI_GENERATED')
  expect(dialog.text()).toContain('Current benefits (2)')
})

it('retains edits and displays a safe error when the server rejects a stale version', async () => {
  const { writes } = setup({ failSave: true })
  const dialog = await open()
  await dialog.get('[aria-label="Edit IT cost reduction"]').trigger('click')
  await dialog.get('#bv-name').setValue('Reviewed cost reduction')
  await dialog.get('form').trigger('submit')
  await flushPromises()
  expect(writes).toHaveLength(1)
  expect(dialog.text()).toContain('Benefit was changed by someone else.')
  expect(dialog.get<HTMLInputElement>('#bv-name').element.value).toBe('Reviewed cost reduction')
})

it('shows loading, empty and retryable read-error states', async () => {
  const options = { failList: true }
  setup(options)
  expect(wrapper!.text()).toContain('Loading benefits')
  await flushPromises()
  expect(wrapper!.text()).toContain('Benefits unavailable.')
  options.failList = false
  await wrapper!.get('button').trigger('click')
  await flushPromises()
  expect(wrapper!.text()).toContain('€350K/year')
})

it('hides authoring actions for a reader but allows viewing saved benefits', async () => {
  vi.mocked(getEffectiveCapabilities).mockResolvedValue({ resource_type: 'use_case', edit: false })
  setup()
  await flushPromises()
  expect(wrapper!.text()).not.toContain('Propose with AI')
  expect(wrapper!.text()).not.toContain('Add value')
  await wrapper!.get('.bv-name').trigger('click')
  await flushPromises()
  expect(wrapper!.find('dialog').exists()).toBe(true)
  expect(wrapper!.find('form').exists()).toBe(false)
  expect(wrapper!.find('[aria-label="Edit IT cost reduction"]').exists()).toBe(false)
})

it('retries AI errors without changing saved benefits or unsaved manual input', async () => {
  const options = { failAi: true }
  const { writes } = setup(options)
  const dialog = await open('Propose with AI')
  await dialog.get('#bv-name').setValue('Unsaved manual benefit')
  await dialog
    .findAll('button')
    .find((button) => button.text().includes('Suggest with AI'))!
    .trigger('click')
  await flushPromises()
  expect(dialog.text()).toContain('Suggestions are unavailable.')
  expect(dialog.get<HTMLInputElement>('#bv-name').element.value).toBe('Unsaved manual benefit')
  options.failAi = false
  await dialog
    .findAll('button')
    .find((button) => button.text().includes('Retry with AI'))!
    .trigger('click')
  await flushPromises()
  expect(dialog.find('.bv-proposal').exists()).toBe(true)
  expect(writes).toHaveLength(0)
})

it('hides AI proposals in both the card and manual benefit dialog when unavailable', async () => {
  // Benefits can still be maintained without configured generation.
  setup({ available: false, empty: true })
  await flushPromises()
  expect(wrapper!.find('.bv-card__ai').exists()).toBe(false)
  expect(wrapper!.text()).not.toContain('explore suggestions with AI')
  await wrapper!.get('.bv-card__footer button').trigger('click')
  await flushPromises()
  expect(wrapper!.find('.bv-ai').exists()).toBe(false)
  expect(wrapper!.findComponent(BusinessValueDialog).exists()).toBe(true)
})
