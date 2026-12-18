import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import AiMapperPanel from './AiMapperPanel.vue'
import { getEffectiveCapabilities } from '../../services/authorization'
import {
  clearMapping,
  decideMapping,
  getMapping,
  startMapping,
  type AnalysisRead,
} from '../../services/aiMapping'
import {
  clearCollectionMapping,
  decideCollectionMapping,
  getCollectionMapping,
  startCollectionMapping,
  type CollectionAnalysisRead,
} from '../../services/collectionMapping'
import {
  clearPhysicalMapping,
  decidePhysicalMapping,
  getPhysicalMapping,
  startPhysicalMapping,
  type PhysicalAnalysisRead,
} from '../../services/physicalMapping'

vi.mock('../../services/physicalMapping', async (original) => ({
  ...(await original<typeof import('../../services/physicalMapping')>()),
  startPhysicalMapping: vi.fn(),
  getPhysicalMapping: vi.fn(),
  decidePhysicalMapping: vi.fn(),
  clearPhysicalMapping: vi.fn(),
}))

vi.mock('../../services/collectionMapping', async (original) => ({
  ...(await original<typeof import('../../services/collectionMapping')>()),
  startCollectionMapping: vi.fn(),
  getCollectionMapping: vi.fn(),
  decideCollectionMapping: vi.fn(),
  clearCollectionMapping: vi.fn(),
}))

vi.mock('../../services/aiMapping', async (original) => ({
  ...(await original<typeof import('../../services/aiMapping')>()),
  startMapping: vi.fn(),
  getMapping: vi.fn(),
  decideMapping: vi.fn(),
  clearMapping: vi.fn(),
}))
const base: AnalysisRead = {
  id: 7,
  requester_id: 1,
  glossary_id: 20,
  asset_id: 40,
  status: 'completed',
  scope_context: {
    name: 'application_registry',
    type: 'table',
    qualified_name: 'CMDB.application_registry',
  },
  prompt_version: 'v1',
  model_identifier: 'mock',
  provider: 'openai',
  term_count: 7,
  asset_count: 18,
  total_batches: 1,
  completed_batches: 1,
  failed_batches: 0,
  failure_code: null,
  created_at: '2026-11-05T12:00:00',
  updated_at: '2026-11-05T12:00:00',
  completed_at: '2026-11-05T12:00:00',
  suggestions: [1, 2, 3].map((id) => ({
    id,
    business_term_id: 100 + id,
    asset_id: 200 + id,
    reason: '<script>untrusted metadata</script>',
    term_context: { name: `Term ${id}` },
    asset_context: {
      name: `Column ${id}`,
      type: 'column',
      qualified_name: `CMDB.registry.column_${id}`,
    },
    status: 'pending',
    reviewer_id: null,
    decided_at: null,
  })),
}
const mounts: ReturnType<typeof mount>[] = []
function open(
  saved = true,
  canManage = true,
  collectionContext = false,
  physicalContext = false,
  canRead = false,
) {
  // Lightweight picker stub isolates review behavior; browser tests exercise the real accessible selector.
  window.history.replaceState(
    {},
    '',
    `/#${physicalContext ? 'logical-data-models' : collectionContext ? 'business-layer/collections' : 'glossary'}/20/ai-mapper${saved ? '?analysis=7' : ''}`,
  )
  const wrapper = mount(AiMapperPanel, {
    props: { ownerId: 20, canManage, collectionContext, physicalContext, canRead },
    global: {
      stubs: {
        AppSelect: {
          template:
            '<button data-select @click="$emit(\'update:modelValue\', 40)">Select scope</button>',
          emits: ['update:modelValue'],
        },
      },
    },
  })

  mounts.push(wrapper)
  return wrapper
}

describe('Logical-to-physical mapper', () => {
  const physical: PhysicalAnalysisRead = {
    ...base,
    logical_model_id: 20,
    concept_count: 7,
    suggestions: [1, 2].map((id) => ({
      id,
      asset_id: 200 + id,
      logical_entity_id: id === 1 ? 50 : null,
      logical_attribute_id: id === 2 ? 50 : null,
      reason: 'Matching implementation',
      logical_context: {
        name: id === 1 ? 'Customer entity' : 'Customer name',
        kind: id === 1 ? 'logical_entity' : 'logical_attribute',
        parent: id === 2 ? { name: 'Customer entity' } : null,
      },
      asset_context: {
        name: id === 1 ? 'Customers table' : 'Customer name column',
        type: id === 1 ? 'table' : 'column',
        qualified_name: 'CRM.customers',
      },
      status: 'pending',
      reviewer_id: null,
      decided_at: null,
    })),
  }
  beforeEach(() => {
    vi.mocked(getPhysicalMapping).mockResolvedValue(structuredClone(physical))
    vi.mocked(startPhysicalMapping).mockResolvedValue(structuredClone(physical))
    vi.mocked(clearPhysicalMapping).mockResolvedValue(undefined)
  })
  it('queues an explicit asset selection and restores asset rather than model scope', async () => {
    const wrapper = open(false, true, false, true)
    expect(wrapper.text()).toContain('Entity–Table and Attribute–Column')
    expect(startPhysicalMapping).not.toHaveBeenCalled()
    await wrapper.get('[data-select]').trigger('click')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(startPhysicalMapping).toHaveBeenCalledExactlyOnceWith(20, { asset_id: 40 })
    expect(startMapping).not.toHaveBeenCalled()
    expect(startCollectionMapping).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('application_registry')
    expect(wrapper.text()).toContain('7 logical concepts')
    expect(wrapper.get('[data-suggestion-id="1"] a').attributes('href')).toBe(
      '#logical-data-models/20/entities/50',
    )
    expect(wrapper.get('[data-suggestion-id="2"] a').attributes('href')).toBe(
      '#logical-data-models/20/attributes/50',
    )
  })
  it('restores independent decisions using only the model-scoped API', async () => {
    const wrapper = open(true, true, false, true)
    await flushPromises()
    expect(getPhysicalMapping).toHaveBeenCalledWith(20, 7, expect.any(AbortSignal))
    expect(getMapping).not.toHaveBeenCalled()
    vi.mocked(decidePhysicalMapping).mockResolvedValueOnce({
      ...physical.suggestions![0],
      status: 'accepted',
    })
    await wrapper.get('[data-suggestion-id="1"] button').trigger('click')
    await flushPromises()
    vi.mocked(decidePhysicalMapping).mockResolvedValueOnce({
      ...physical.suggestions![1],
      status: 'declined',
    })
    await wrapper.get('[data-suggestion-id="2"] button:last-child').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-suggestion-id="1"]').text()).toContain('Accepted')
    expect(wrapper.get('[data-suggestion-id="2"]').text()).toContain('Declined')
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    expect(decidePhysicalMapping).toHaveBeenNthCalledWith(1, 20, 7, 1, 'accept')
    expect(decidePhysicalMapping).toHaveBeenNthCalledWith(2, 20, 7, 2, 'decline')
    expect(decideMapping).not.toHaveBeenCalled()
  })
  it('blocks saved reviews when model governance permission is absent', async () => {
    const wrapper = open(true, false, false, true)
    await flushPromises()
    expect(getPhysicalMapping).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('Logical Data Model. Your access')
  })
})

describe('Collection logical mapper', () => {
  const collection: CollectionAnalysisRead = {
    ...base,
    logical_model_id: 40,
    concept_count: 18,
    scope_context: { id: 40, name: 'Customer model', code: 'CUSTOMER' },
    suggestions: [1, 2].map((id) => ({
      id,
      business_term_id: 100 + id,
      logical_entity_id: id === 1 ? 50 : null,
      logical_attribute_id: id === 2 ? 50 : null,
      reason: 'Matching customer meaning',
      term_context: { name: id === 1 ? 'Customer' : 'Customer name' },
      logical_context: {
        name: id === 1 ? 'Customer entity' : 'Name attribute',
        kind: id === 1 ? 'logical_entity' : 'logical_attribute',
        model_name: 'Customer model',
        parent: id === 2 ? { name: 'Customer entity' } : null,
      },
      status: 'pending',
      reviewer_id: null,
      decided_at: null,
    })),
  }
  beforeEach(() => {
    vi.mocked(getCollectionMapping).mockResolvedValue(structuredClone(collection))
    vi.mocked(startCollectionMapping).mockResolvedValue(structuredClone(collection))
    vi.mocked(clearCollectionMapping).mockResolvedValue(undefined)
  })
  it('queues a logical model only after explicit Analyze', async () => {
    const wrapper = open(false, true, true)
    expect(wrapper.text()).toContain('Object–Entity and Attribute–Attribute')
    expect(startCollectionMapping).not.toHaveBeenCalled()
    await wrapper.get('[data-select]').trigger('click')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(startCollectionMapping).toHaveBeenCalledExactlyOnceWith(20, { logical_model_id: 40 })
    expect(startMapping).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('Customer model')
    expect(wrapper.text()).toContain('Logical entity')
    expect(wrapper.text()).toContain('Logical attribute')
    expect(wrapper.get('[data-suggestion-id="1"] a').attributes('href')).toBe('#business-terms/101')
  })
  it('restores, independently accepts and declines, and keeps both proposal rows', async () => {
    const wrapper = open(true, true, true)
    await flushPromises()
    expect(getMapping).not.toHaveBeenCalled()
    vi.mocked(decideCollectionMapping).mockResolvedValueOnce({
      ...collection.suggestions![0],
      status: 'accepted',
    })
    await wrapper.get('[data-suggestion-id="1"] button').trigger('click')
    await flushPromises()
    vi.mocked(decideCollectionMapping).mockResolvedValueOnce({
      ...collection.suggestions![1],
      status: 'declined',
    })
    await wrapper.get('[data-suggestion-id="2"] button:last-child').trigger('click')
    await flushPromises()
    expect(wrapper.findAll('tbody tr')).toHaveLength(2)
    expect(wrapper.get('[data-suggestion-id="1"]').text()).toContain('Accepted')
    expect(wrapper.get('[data-suggestion-id="2"]').text()).toContain('Declined')
    expect(decideCollectionMapping).toHaveBeenNthCalledWith(1, 20, 7, 1, 'accept')
    expect(decideCollectionMapping).toHaveBeenNthCalledWith(2, 20, 7, 2, 'decline')
    expect(decideMapping).not.toHaveBeenCalled()
  })
  it('keeps Collection reviews unavailable without curation permission', async () => {
    const wrapper = open(true, false, true)
    await flushPromises()
    expect(getCollectionMapping).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('permission')
  })
})
beforeEach(() => {
  // Every test starts with an independent server-owned review list.
  vi.mocked(getMapping).mockResolvedValue(structuredClone(base))
  vi.mocked(clearMapping).mockResolvedValue(undefined)
  vi.mocked(startMapping).mockResolvedValue(structuredClone(base))
})
afterEach(() => {
  for (const wrapper of mounts.splice(0)) wrapper.unmount()
  vi.clearAllMocks()
  vi.useRealTimers()
})

describe('AI mapper review', () => {
  it('requires an explicit scope before analyzing a new mapping', async () => {
    // An empty selection never starts a paid analysis.
    const wrapper = open(false)
    await flushPromises()
    expect(wrapper.get('.ai-mapper__analyze').attributes('disabled')).toBeDefined()
    await wrapper.get('[data-select]').trigger('click')
    expect(wrapper.get('.ai-mapper__analyze').attributes('disabled')).toBeUndefined()
  })

  it.each([
    ['queue_timeout', 'failed', '1-minute limit'],
    ['execution_timeout', 'incomplete', '20-second execution limit'],
  ] as const)(
    'shows %s and stops polling without losing proposals',
    async (failure_code, status, message) => {
      vi.useFakeTimers()
      vi.mocked(getMapping).mockResolvedValue({
        ...structuredClone(base),
        status,
        failure_code,
      })
      const wrapper = open()
      await flushPromises()
      expect(wrapper.text()).toContain('Analysis timed out')
      expect(wrapper.text()).toContain(message)
      expect(wrapper.findAll('tbody tr')).toHaveLength(3)
      expect(wrapper.get('[data-suggestion-id="1"] button').attributes('disabled')).toBeUndefined()
      await vi.advanceTimersByTimeAsync(10000)
      expect(getMapping).toHaveBeenCalledTimes(1)
    },
  )
  it('shows setup only and never starts a paid run on tab entry', async () => {
    // Initial entry requires an explicit scope choice and Analyze click.
    const wrapper = open(false)
    expect(wrapper.find('table').exists()).toBe(false)
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    await wrapper.get('[data-select]').trigger('click')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(startMapping).toHaveBeenCalledExactlyOnceWith(20, { asset_id: 40 })
    expect(window.location.hash).toContain('analysis=7')
  })
  it('keeps all rows in order through independent authoritative decisions and retry', async () => {
    // A failed decision stays pending and other rows are usable while one request is in flight.
    const wrapper = open()
    await flushPromises()
    expect(startMapping).not.toHaveBeenCalled()
    expect(wrapper.find('script').exists()).toBe(false)
    expect(wrapper.text()).toContain('<script>untrusted metadata</script>')
    let resolve: (value: NonNullable<AnalysisRead['suggestions']>[number]) => void = () => {}
    vi.mocked(decideMapping).mockReturnValueOnce(
      new Promise((done) => {
        resolve = done
      }),
    )
    await wrapper.get('[data-suggestion-id="1"] button').trigger('click')
    expect(wrapper.get('[data-suggestion-id="1"] button').attributes('disabled')).toBeDefined()
    expect(wrapper.get('[data-suggestion-id="2"] button').attributes('disabled')).toBeUndefined()
    resolve({ ...base.suggestions![0], status: 'accepted', reviewer_id: 1 })
    await flushPromises()
    expect(wrapper.get('[data-suggestion-id="1"]').text()).toContain('Accepted')
    vi.mocked(decideMapping).mockRejectedValueOnce(new Error('Temporary failure'))
    await wrapper.get('[data-suggestion-id="2"] button').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-suggestion-id="2"]').text()).toContain('Temporary failure')
    expect(wrapper.get('[data-suggestion-id="2"] button').attributes('disabled')).toBeUndefined()
    vi.mocked(decideMapping).mockResolvedValueOnce({
      ...base.suggestions![1],
      status: 'declined',
      reviewer_id: 1,
    })
    await wrapper.get('[data-suggestion-id="2"] button:last-child').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-suggestion-id="2"]').text()).toContain('Declined')
    expect(wrapper.findAll('tbody tr').map((row) => row.attributes('data-suggestion-id'))).toEqual([
      '1',
      '2',
      '3',
    ])
    expect(decideMapping).toHaveBeenLastCalledWith(20, 7, 2, 'decline')
  })
  it('polls queued runs and cancels scheduled work when unmounted', async () => {
    // Leaving the tab prevents background polling from outliving its owner.
    vi.useFakeTimers()
    vi.mocked(getMapping).mockResolvedValue({ ...structuredClone(base), status: 'running' })
    const wrapper = open()
    await flushPromises()
    expect(wrapper.text()).toContain('Analyzing glossary and selected assets…')
    await vi.advanceTimersByTimeAsync(1500)
    expect(getMapping).toHaveBeenCalledTimes(2)
    wrapper.unmount()
    await vi.advanceTimersByTimeAsync(10000)
    expect(getMapping).toHaveBeenCalledTimes(2)
  })
  it.each(['completed', 'incomplete', 'failed'] as const)(
    'renders the %s empty terminal state',
    async (status) => {
      // Empty and partial analyses do not imply complete successful coverage.
      vi.mocked(getMapping).mockResolvedValue({ ...structuredClone(base), status, suggestions: [] })
      const wrapper = open()
      await flushPromises()
      expect(wrapper.find('table').exists()).toBe(false)
      expect(wrapper.text()).toContain(
        status === 'completed'
          ? 'No mappings were proposed'
          : status === 'incomplete'
            ? 'Analysis incomplete'
            : 'Analysis failed',
      )
    },
  )
  it('blocks unauthorized entry without fetching private analysis metadata', async () => {
    // Visibility of the tab never grants the ability to load or write a review.
    const wrapper = open(true, false)
    await flushPromises()
    expect(getMapping).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('do not have permission')
  })
})

describe('clear saved analysis', () => {
  it('requires confirmation and resets the saved URL only after successful cleanup', async () => {
    // Cancel preserves decisions; successful deletion removes this bookmark and returns to setup.
    const wrapper = open()
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Clear analysis')!
      .trigger('click')
    await flushPromises()
    let dialog = document.querySelector<HTMLDialogElement>('dialog[open]')!
    expect(dialog.textContent).toContain(
      'Accepted business term–asset links and audit history will be kept',
    )
    dialog.querySelectorAll('button')[0].click()
    await flushPromises()
    expect(clearMapping).not.toHaveBeenCalled()
    expect(wrapper.findAll('tbody tr')).toHaveLength(3)
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Clear analysis')!
      .trigger('click')
    await flushPromises()
    dialog = document.querySelector<HTMLDialogElement>('dialog[open]')!
    dialog.querySelectorAll('button')[1].click()
    await flushPromises()
    expect(clearMapping).toHaveBeenCalledExactlyOnceWith(20, 7)
    expect(wrapper.find('table').exists()).toBe(false)
    expect(window.location.hash).not.toContain('analysis=')
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    expect(startMapping).not.toHaveBeenCalled()
  })
  it('retains all rows and the run URL when cleanup fails and permits retry', async () => {
    // Failed deletion never discards the user's pending review state.
    vi.mocked(clearMapping).mockRejectedValueOnce(new Error('Cleanup temporarily unavailable'))
    const wrapper = open()
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Clear analysis')!
      .trigger('click')
    await flushPromises()
    document.querySelector<HTMLDialogElement>('dialog[open]')!.querySelectorAll('button')[1].click()
    await flushPromises()
    expect(wrapper.text()).toContain('Cleanup temporarily unavailable')
    expect(wrapper.findAll('tbody tr')).toHaveLength(3)
    expect(window.location.hash).toContain('analysis=7')
    expect(
      wrapper
        .findAll('button')
        .find((button) => button.text() === 'Clear analysis')!
        .attributes('disabled'),
    ).toBeUndefined()
  })
  it.each(['queued', 'running'] as const)('can reset a %s run and stop polling', async (status) => {
    // Reset stays available even when no worker starts or a provider is still processing.
    vi.useFakeTimers()
    vi.mocked(getMapping).mockResolvedValue({ ...structuredClone(base), status })
    const wrapper = open()
    await flushPromises()
    const button = wrapper.findAll('button').find((item) => item.text() === 'Clear analysis')!
    expect(button.attributes('disabled')).toBeUndefined()
    if (status === 'queued') expect(wrapper.text()).toContain('Waiting for the analysis worker')
    await button.trigger('click')
    await flushPromises()
    document.querySelector<HTMLDialogElement>('dialog[open]')!.querySelectorAll('button')[1].click()
    await flushPromises()
    await vi.advanceTimersByTimeAsync(5000)
    expect(clearMapping).toHaveBeenCalledExactlyOnceWith(20, 7)
    expect(getMapping).toHaveBeenCalledTimes(1)
    expect(window.location.hash).not.toContain('analysis=')
    expect(wrapper.text()).not.toContain('Analyzing…')
  })
  it('ignores a late status response after reset', async () => {
    // Reset aborts an in-flight poll; even a late transport response cannot restore deleted state.
    vi.useFakeTimers()
    vi.mocked(getMapping).mockResolvedValueOnce({ ...structuredClone(base), status: 'running' })
    const wrapper = open()
    await flushPromises()
    let resolve: (value: AnalysisRead) => void = () => {}
    vi.mocked(getMapping).mockReturnValueOnce(
      new Promise((done) => {
        resolve = done
      }),
    )
    await vi.advanceTimersByTimeAsync(1500)
    const calls = vi.mocked(getMapping).mock.calls
    const signal = calls[calls.length - 1][2]!
    await wrapper
      .findAll('button')
      .find((item) => item.text() === 'Clear analysis')!
      .trigger('click')
    await flushPromises()
    document.querySelector<HTMLDialogElement>('dialog[open]')!.querySelectorAll('button')[1].click()
    await flushPromises()
    expect(signal.aborted).toBe(true)
    resolve({ ...structuredClone(base), status: 'running' })
    await flushPromises()
    expect(wrapper.text()).not.toContain('Analyzing…')
    expect(window.location.hash).not.toContain('analysis=')
  })
})

it('keeps proposal history and safe-stop declines available when contributions are disabled', async () => {
  // Restricting new work must not hide previously recorded proposals or prevent their rejection.
  vi.mocked(getEffectiveCapabilities).mockResolvedValue({
    resource_type: 'glossary',
    edit: false,
    read_contribution_history: true,
    contribution_restriction: {
      code: 'DOMAIN_CONTRIBUTION_DISABLED',
      action: 'edit',
      group: 'catalogue_foundation',
      message: 'Contributions are restricted.',
    },
  })
  vi.mocked(decideMapping).mockResolvedValue({ ...base.suggestions![0], status: 'declined' })
  const page = open(true, false, false, false, true)
  await flushPromises()
  expect(getMapping).toHaveBeenCalledWith(20, 7, expect.any(AbortSignal))
  expect(page.findAll('[data-suggestion-id]')).toHaveLength(base.suggestions!.length)
  expect(page.findAll('button').filter((button) => button.text().includes('Accept'))).toHaveLength(
    0,
  )
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(startMapping).not.toHaveBeenCalled()
  await page.get('[data-suggestion-id="1"] button[aria-label^="Decline"]').trigger('click')
  await flushPromises()
  expect(decideMapping).toHaveBeenCalledWith(20, 7, 1, 'decline')
  expect(page.findAll('[data-suggestion-id]')).toHaveLength(base.suggestions!.length)
})
