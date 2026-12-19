import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { RevisionComparisonResponse, TermRevisionSummary } from '../../services/businessTerms'
import BusinessTermRevisionHistory from './BusinessTermRevisionHistory.vue'

const comparisonMock = vi.hoisted(() => vi.fn())
vi.mock('../../services/businessTerms', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../services/businessTerms')>()),
  getTermRevisionComparison: comparisonMock,
}))

enableAutoUnmount(afterEach)

const revision = (id: number, number: number, state: TermRevisionSummary['state']) => ({
  id,
  business_term_id: 7,
  revision_number: number,
  parent_revision_id: null,
  name: 'Application',
  state,
  change_reason: null,
  created_by_id: 1,
  created_at: '2026-10-16T09:00:00',
  published_by_id: null,
  published_at: null,
})
const revisions: TermRevisionSummary[] = [revision(12, 2, 'draft'), revision(11, 1, 'published')]

const compared = (id: number, number: number, state: TermRevisionSummary['state']) => ({
  id,
  revision_number: number,
  state,
  name: 'Application',
  change_reason: null,
  created_at: '2026-10-16T09:00:00',
  created_by: { id: 5, display_name: 'Clara Fischer' },
  published_at: null,
})
const mockupComparison: RevisionComparisonResponse = {
  business_term_id: 7,
  older: compared(11, 1, 'published'),
  newer: compared(12, 2, 'draft'),
  name: null,
  definition: {
    before: 'A software solution used to support business or operational capabilities.',
    after:
      'A software solution used to support business processes and operational capabilities, including the services and data they depend on.',
  },
  properties: [],
  data_product_relationships: {
    available: true,
    added: [{ id: 3, name: 'Application Portfolio' }],
    removed: [],
  },
  changed_field_count: 2,
}

function mountHistory() {
  return mount(BusinessTermRevisionHistory, {
    props: { termId: 7, revisions },
    attachTo: document.body,
  })
}
const panelText = () => document.querySelector('.revision-comparison-popover')?.textContent ?? ''

describe('BusinessTermRevisionHistory', () => {
  beforeEach(() => {
    comparisonMock.mockReset()
    vi.useFakeTimers()
  })
  afterEach(() => {
    vi.useRealTimers()
  })

  it('previews the next revision after a short hover delay', async () => {
    comparisonMock.mockResolvedValue(mockupComparison)
    const wrapper = mountHistory()
    const row = wrapper.findAll('li')[1]
    await row.trigger('mouseenter')
    await vi.advanceTimersByTimeAsync(100)
    expect(comparisonMock).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(250)
    await flushPromises()

    expect(comparisonMock).toHaveBeenCalledWith(7, 11)
    expect(row.classes()).toContain('business-term-history__row--active')
    const text = panelText()
    expect(text).toContain('Revision changes')
    expect(text).toContain('Version 1 · Published')
    expect(text).toContain('Version 2 · Draft')
    expect(text).toContain('16 Oct 2026 · Updated by Clara Fischer')
    expect(text).toContain('Description')
    expect(document.querySelector('.revision-comparison__deleted')?.textContent).toContain(
      'business or operational capabilities',
    )
    expect(document.querySelector('.revision-comparison__added')?.textContent).toContain(
      'including the services and data they depend on',
    )
    expect(text).toContain('Application Portfolio')
    expect(text).toContain('2 fields changed')
    expect(text).toContain('Hover to preview · Click version to keep open')
  })

  it('identifies an agent-authored revision independently of the human owner', async () => {
    // Recorded integration authorship must not be reported as missing or attributed to the owner.
    comparisonMock.mockResolvedValue({
      ...mockupComparison,
      newer: { ...compared(12, 2, 'draft'), created_by: null, creator_agent_id: 73 },
    })
    const wrapper = mountHistory()
    await wrapper.findAll('button.business-term-history__version')[1].trigger('click')
    await flushPromises()
    expect(panelText()).toContain('Updated by External agent #73')
    expect(panelText()).not.toContain('Editor not recorded')
  })

  it('shows a relationship-only revision as a change with its predicate and target', async () => {
    // Publishing an assertion can leave every text field unchanged.
    comparisonMock.mockResolvedValue({
      ...mockupComparison,
      newer: compared(12, 2, 'published'),
      definition: null,
      data_product_relationships: { available: true, added: [], removed: [] },
      term_relationships: {
        available: true,
        added: [
          {
            id: 21,
            relationship_type_id: 3,
            type_label: 'Related to',
            object_term_id: 9,
            object_name: 'Customer',
            is_critical: false,
          },
        ],
        removed: [],
      },
      changed_field_count: 1,
    })
    const wrapper = mountHistory()
    await wrapper.findAll('button.business-term-history__version')[1].trigger('click')
    await flushPromises()

    expect(panelText()).toContain('Term relationships')
    expect(panelText()).toContain('Added: Related to Customer')
    expect(panelText()).toContain('1 field changed')
    expect(panelText()).not.toContain('No changes between these revisions.')
  })

  it('pins on click and closes with Escape, returning focus to the version', async () => {
    comparisonMock.mockResolvedValue(mockupComparison)
    const wrapper = mountHistory()
    const button = wrapper.findAll('button.business-term-history__version')[1]
    await button.trigger('click')
    await flushPromises()
    expect(button.attributes('aria-expanded')).toBe('true')
    expect(panelText()).toContain('Pinned open')

    // Leaving the row does not dismiss a pinned comparison.
    await wrapper.findAll('li')[1].trigger('mouseleave')
    await vi.advanceTimersByTimeAsync(500)
    expect(panelText()).toContain('Revision changes')

    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await flushPromises()
    expect(button.attributes('aria-expanded')).toBe('false')
    expect(panelText()).toBe('')
    expect(document.activeElement).toBe(button.element)
  })

  it('dismisses a pinned comparison on outside click and via the close button', async () => {
    comparisonMock.mockResolvedValue(mockupComparison)
    const wrapper = mountHistory()
    const button = wrapper.findAll('button.business-term-history__version')[1]
    await button.trigger('click')
    await flushPromises()
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    await flushPromises()
    expect(panelText()).toBe('')

    await button.trigger('click')
    await flushPromises()
    ;(document.querySelector('[aria-label="Close revision changes"]') as HTMLElement).click()
    await flushPromises()
    expect(panelText()).toBe('')
  })

  it('ignores a slow comparison for a previously selected version', async () => {
    let resolveOld: (value: RevisionComparisonResponse) => void = () => undefined
    comparisonMock
      .mockReturnValueOnce(new Promise((resolve) => (resolveOld = resolve)))
      .mockResolvedValueOnce({
        ...mockupComparison,
        older: compared(12, 2, 'draft'),
        newer: null,
        definition: null,
        data_product_relationships: null,
        changed_field_count: 0,
      })
    const wrapper = mountHistory()
    const buttons = wrapper.findAll('button.business-term-history__version')
    await buttons[1].trigger('click')
    await buttons[0].trigger('click')
    await flushPromises()
    resolveOld(mockupComparison)
    await flushPromises()
    expect(panelText()).toContain('No later revision to compare.')
    expect(panelText()).not.toContain('Application Portfolio')
  })

  it('shows an inline error with a working Retry action', async () => {
    comparisonMock.mockRejectedValueOnce(new Error('boom')).mockResolvedValueOnce(mockupComparison)
    const wrapper = mountHistory()
    await wrapper.findAll('button.business-term-history__version')[1].trigger('click')
    await flushPromises()
    expect(panelText()).toContain('Revision changes could not be loaded.')
    ;(
      [...document.querySelectorAll('.revision-comparison-popover button')].find(
        (element) => element.textContent?.trim() === 'Retry',
      ) as HTMLElement
    ).click()
    await flushPromises()
    expect(panelText()).toContain('2 fields changed')
  })

  it('explains identical revisions and unavailable relationship history', async () => {
    comparisonMock.mockResolvedValueOnce({
      ...mockupComparison,
      definition: null,
      data_product_relationships: { available: true, added: [], removed: [] },
      changed_field_count: 0,
    })
    const wrapper = mountHistory()
    const button = wrapper.findAll('button.business-term-history__version')[1]
    await button.trigger('click')
    await flushPromises()
    expect(panelText()).toContain('No changes between these revisions.')
    expect(panelText()).not.toContain('Data product relationships')

    await button.trigger('click')
    comparisonMock.mockResolvedValueOnce({
      ...mockupComparison,
      definition: null,
      data_product_relationships: {
        available: false,
        unavailable_reason: 'Data product relationship history was not fully recorded.',
      },
      changed_field_count: 0,
    })
    await wrapper.setProps({ revisions: [...revisions] })
    await button.trigger('click')
    await flushPromises()
    expect(panelText()).toContain('Data product relationships')
    expect(panelText()).toContain('was not fully recorded')
  })
})
