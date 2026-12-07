import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import TargetTermPicker from './TargetTermPicker.vue'
import { searchTargetTerms } from '../../services/relationships'
import { searchRelationshipTargetGlossaries } from '../../services/glossaries'
import { subjectTerm } from './testData'

vi.mock('../../services/relationships', () => ({ searchTargetTerms: vi.fn() }))
vi.mock('../../services/glossaries', () => ({ searchRelationshipTargetGlossaries: vi.fn() }))
enableAutoUnmount(afterEach)
afterEach(() => {
  vi.useRealTimers()
  vi.clearAllMocks()
})
it('keeps the glossary search open when its focused change button is replaced', async () => {
  vi.useFakeTimers()
  const external = {
    id: 11,
    name: 'Customer & Party',
    description: 'Terms about customers and their roles.',
    business_term_count: 1,
    is_current_glossary: false,
  }
  vi.mocked(searchRelationshipTargetGlossaries).mockResolvedValue([external])
  vi.mocked(searchTargetTerms).mockResolvedValue([])
  const wrapper = mount(TargetTermPicker, {
    attachTo: document.body,
    props: {
      id: 'target',
      contextGlossaryId: 10,
      contextTermId: 4,
      relationshipTypeId: null,
      glossaryNames: new Map([[10, 'Customer glossary']]),
      modelValue: null,
    },
  })
  await flushPromises()

  const addButton = wrapper.get('#target-glossary-add')
  ;(addButton.element as HTMLButtonElement).focus()
  await addButton.trigger('click')
  await flushPromises()

  expect(wrapper.text()).toContain('Customer glossary')
  expect(wrapper.text()).toContain('Current glossary')
  expect(wrapper.find('[aria-label="Remove Customer glossary from search scope"]').exists()).toBe(
    false,
  )
  expect(wrapper.find('#target-glossary-search').exists()).toBe(true)
  expect(document.activeElement).toBe(wrapper.get('#target-glossary-search').element)
  expect(wrapper.text()).toContain('Customer & Party')
  expect(wrapper.text()).toContain('1 business term')
  expect(wrapper.text()).toContain('Terms about customers and their roles.')
  expect(searchRelationshipTargetGlossaries).toHaveBeenCalledWith(10, '', [10], expect.anything())
  wrapper.unmount()
})

it('explains when the source glossary does not allow external glossary selection', async () => {
  vi.mocked(searchTargetTerms).mockResolvedValue([])
  const wrapper = mount(TargetTermPicker, {
    props: {
      id: 'target',
      contextGlossaryId: 10,
      contextTermId: 4,
      relationshipTypeId: null,
      glossaryNames: new Map([[10, 'Customer glossary']]),
      allowAdditionalGlossaries: false,
      modelValue: null,
    },
  })

  expect(wrapper.find('#target-glossary-add').exists()).toBe(false)
  expect(wrapper.text()).toContain(
    'The current glossary does not allow outgoing cross-glossary relationships.',
  )
})

it('does not let an older glossary query replace newer results', async () => {
  vi.useFakeTimers()
  const staleGlossary = {
    id: 11,
    name: 'Customer & Party',
    description: 'Customer terminology.',
    business_term_count: 1,
    is_current_glossary: false,
  }
  const currentGlossary = {
    id: 12,
    name: 'Product',
    description: 'Product terminology.',
    business_term_count: 24,
    is_current_glossary: false,
  }
  let resolveStale!: (
    result: Awaited<ReturnType<typeof searchRelationshipTargetGlossaries>>,
  ) => void
  const staleResponse = new Promise<Awaited<ReturnType<typeof searchRelationshipTargetGlossaries>>>(
    (resolve) => {
      resolveStale = resolve
    },
  )
  vi.mocked(searchRelationshipTargetGlossaries).mockImplementation((_source, query) =>
    query ? Promise.resolve([currentGlossary]) : staleResponse,
  )
  vi.mocked(searchTargetTerms).mockResolvedValue([])
  const wrapper = mount(TargetTermPicker, {
    props: {
      id: 'target',
      contextGlossaryId: 10,
      contextTermId: 4,
      relationshipTypeId: null,
      glossaryNames: new Map([[10, 'Customer glossary']]),
      modelValue: null,
    },
  })

  await wrapper.get('#target-glossary-add').trigger('click')
  await wrapper.get('#target-glossary-search').setValue('Product')
  await vi.advanceTimersByTimeAsync(250)
  await flushPromises()
  expect(wrapper.text()).toContain('Product terminology.')

  resolveStale([staleGlossary])
  await flushPromises()
  expect(wrapper.text()).toContain('Product terminology.')
  expect(wrapper.text()).not.toContain('Customer terminology.')
})

it('retries the same scoped relationship query without selecting or creating a relationship', async () => {
  // Scope and exclusions are part of the failed request, not inferred later from a different response.
  vi.useFakeTimers()
  vi.mocked(searchRelationshipTargetGlossaries).mockResolvedValue([
    {
      id: 10,
      name: 'Customer glossary',
      description: '',
      business_term_count: 1,
      is_current_glossary: true,
    },
  ])
  vi.mocked(searchTargetTerms)
    .mockResolvedValueOnce([])
    .mockRejectedValueOnce(new Error('503'))
    .mockResolvedValueOnce([{ ...subjectTerm, id: 7 }])
  const wrapper = mount(TargetTermPicker, {
    props: {
      id: 'target',
      contextGlossaryId: 10,
      contextTermId: 4,
      relationshipTypeId: null,
      excludeTermId: 4,
      glossaryNames: new Map([[10, 'Customer glossary']]),
      modelValue: null,
    },
  })
  await flushPromises()
  await wrapper.get('input[type=search]').setValue('Customer & account')
  await vi.advanceTimersByTimeAsync(250)
  await flushPromises()
  expect(wrapper.get('[role=alert]').text()).toContain('glossary scope are kept')
  await wrapper.get('.retry-notice button').trigger('click')
  await flushPromises()
  expect(
    vi
      .mocked(searchTargetTerms)
      .mock.calls.slice(-2)
      .map(([query, source, glossaries, typeId]) => [query, source, glossaries, typeId]),
  ).toEqual([
    ['Customer & account', 4, [10], null],
    ['Customer & account', 4, [10], null],
  ])
  expect(wrapper.text()).toContain('Customer')
  expect(wrapper.get<HTMLInputElement>('input[type=search]').element.value).toBe(
    'Customer & account',
  )
  expect(wrapper.emitted('update:modelValue')).toBeUndefined()
})

it('searches multiple glossaries and clears a target when its glossary leaves the scope', async () => {
  vi.useFakeTimers()
  const firstGlossary = {
    id: 21,
    name: 'Customer & Party',
    description: 'Business terminology for customers.',
    business_term_count: 2,
    is_current_glossary: false,
  }
  const secondGlossary = {
    id: 22,
    name: 'Product',
    description: 'Terms about products.',
    business_term_count: 24,
    is_current_glossary: false,
  }
  const firstTerm = { ...subjectTerm, id: 7, glossary_id: 21, name: 'Customer' }
  const secondTerm = { ...subjectTerm, id: 8, glossary_id: 22, name: 'Product component' }
  vi.mocked(searchRelationshipTargetGlossaries).mockImplementation((_source, _query, excludeIds) =>
    Promise.resolve([firstGlossary, secondGlossary].filter(({ id }) => !excludeIds.includes(id))),
  )
  vi.mocked(searchTargetTerms).mockImplementation((_query, _source, glossaryIds) =>
    Promise.resolve([
      ...(glossaryIds.includes(21) ? [firstTerm] : []),
      ...(glossaryIds.includes(22) ? [secondTerm] : []),
    ]),
  )
  const wrapper = mount(TargetTermPicker, {
    props: {
      id: 'target',
      contextGlossaryId: 20,
      contextTermId: 4,
      relationshipTypeId: 5,
      glossaryNames: new Map([[20, 'Customer glossary']]),
      modelValue: null,
    },
  })
  await flushPromises()
  await wrapper.get('#target-glossary-add').trigger('click')
  await flushPromises()
  expect(wrapper.text()).toContain('2 business terms')
  expect(wrapper.text()).toContain('Business terminology for customers.')
  await wrapper.get('#target-glossary-option-0').trigger('click')
  await vi.advanceTimersByTimeAsync(250)
  await flushPromises()

  expect(wrapper.text()).toContain('Customer & Party')
  expect(wrapper.find('#target-glossary-selector').exists()).toBe(true)
  expect(wrapper.text()).toContain('24 business terms')
  await wrapper.get('#target-glossary-option-0').trigger('click')
  await vi.advanceTimersByTimeAsync(250)
  await flushPromises()

  expect(wrapper.text()).toContain('Product')
  expect(wrapper.find<HTMLInputElement>('input[aria-label^="Select Customer"]').exists()).toBe(true)
  expect(
    wrapper.find<HTMLInputElement>('input[aria-label^="Select Product component"]').exists(),
  ).toBe(true)
  const targetSearchCalls = vi.mocked(searchTargetTerms).mock.calls
  const combinedScope = targetSearchCalls[targetSearchCalls.length - 1]?.[2]
  expect(combinedScope).toEqual([20, 21, 22])

  await wrapper.get<HTMLInputElement>('input[aria-label^="Select Customer"]').setValue(true)
  await wrapper.setProps({ modelValue: firstTerm })
  await wrapper.get('[aria-label="Remove Customer & Party from search scope"]').trigger('click')
  await vi.advanceTimersByTimeAsync(250)
  await flushPromises()

  const modelUpdates = wrapper.emitted('update:modelValue')
  expect(modelUpdates?.[modelUpdates.length - 1]).toEqual([null])
  const latestTermSearch = vi.mocked(searchTargetTerms).mock.calls
  const latestGlossarySearch = vi.mocked(searchRelationshipTargetGlossaries).mock.calls
  expect(latestTermSearch[latestTermSearch.length - 1]?.[2]).toEqual([20, 22])
  expect(latestGlossarySearch[latestGlossarySearch.length - 1]?.[2]).toEqual([20, 22])
  expect(
    wrapper
      .findAll('.target-picker__scope-chip')
      .some((chip) => chip.text().includes('Customer & Party')),
  ).toBe(false)
})
