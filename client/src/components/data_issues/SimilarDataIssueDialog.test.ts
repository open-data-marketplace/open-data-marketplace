import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import SimilarDataIssueDialog from './SimilarDataIssueDialog.vue'
import { findSimilarDataIssues, searchDataIssueCandidates } from '../../services/dataIssueFinder'
import type { SimilarIssuePage } from '../../services/generated/similar_issue_page'

vi.mock('../../services/dataIssueFinder', async (original) => ({
  ...(await original<object>()),
  findSimilarDataIssues: vi.fn(),
  searchDataIssueCandidates: vi.fn(),
}))
enableAutoUnmount(afterEach)
const candidate = {
  id: 8,
  reference: 'DI-8',
  title: 'Missing policy identifiers',
  description: 'Policy IDs are absent after refresh.',
  status: 'IN_PROGRESS',
  data_domain: { id: 11, name: 'Insurance reporting' },
  resolution_summary: null,
  subjectName: 'Policy portfolio',
}
beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(searchDataIssueCandidates).mockResolvedValue({
    items: [candidate],
    checked: 20,
    total: 40,
    nextOffset: 20,
  })
  vi.mocked(findSimilarDataIssues).mockResolvedValue({
    mode: 'existing_issue',
    items: [
      {
        ...candidate,
        category: 'QUALITY',
        quality_dimension: null,
        severity: 'high',
        priority: 'high',
        primary_subject: null,
        similarity_label: 'Very similar',
        similarity_score: 0.9,
        match_reasons: [{ code: 'same_domain', text: 'Same data domain' }],
        created_at: '2026-11-03T12:00:00Z',
        updated_at: '2026-11-03T12:00:00Z',
      },
    ],
    returned_count: 1,
    summary: 'Review this match.',
    query_summary: 'Issue DI-7',
    warnings: [],
    truncated: false,
  } satisfies SimilarIssuePage)
})
function open() {
  // Mount the same dialog contract used by the duplicate closure form.
  return mount(SimilarDataIssueDialog, {
    attachTo: document.body,
    props: { issue: { id: 7, reference: 'DI-7', title: 'Review policy identifiers' } },
  })
}
describe('Similar Data Issue selection', () => {
  it('requires explicit selection and hands a reference back without writing an issue', async () => {
    const wrapper = open()
    await flushPromises()
    expect(wrapper.get('.tag-button--primary').attributes('disabled')).toBeDefined()
    await wrapper.get('input[type=radio]').setValue()
    await wrapper.get('.tag-button--primary').trigger('click')
    expect(wrapper.emitted('selected')?.[0]).toEqual([candidate])
  })
  it('uses the current issue and entered description for AI and shows cautious match wording', async () => {
    const wrapper = open()
    await flushPromises()
    await wrapper.get('input[type=search]').setValue('Identifiers disappear after refresh')
    await wrapper.get('.similar-issue-ai__button').trigger('click')
    await flushPromises()
    expect(findSimilarDataIssues).toHaveBeenCalledWith(
      {
        issue_id: 7,
        description: 'Identifiers disappear after refresh',
        category: 'QUALITY',
        include_closed: true,
        limit: 5,
      },
      expect.any(AbortSignal),
    )
    expect(wrapper.text()).toContain('Very similar')
    expect(wrapper.text()).toContain('Same data domain')
    expect(wrapper.text()).toContain('Similarity is a suggestion')
  })
  it('retains applied search terms when loading another page and clears selection', async () => {
    const wrapper = open()
    await flushPromises()
    await wrapper.get('input[type=search]').setValue('policy')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    await wrapper.get('input[type=radio]').setValue()
    await wrapper.get('input[type=search]').setValue('unsent edit')
    vi.mocked(searchDataIssueCandidates).mockResolvedValueOnce({
      items: [],
      checked: 40,
      total: 40,
      nextOffset: null,
    })
    await wrapper.get('.similar-issue-more').trigger('click')
    await flushPromises()
    expect(searchDataIssueCandidates).toHaveBeenLastCalledWith(
      7,
      'policy',
      true,
      20,
      expect.any(AbortSignal),
    )
    expect(wrapper.get('.tag-button--primary').attributes('disabled')).toBeDefined()
  })
  it('shows availability errors, supports retry and keeps keyword search available', async () => {
    const wrapper = open()
    await flushPromises()
    vi.mocked(findSimilarDataIssues).mockRejectedValueOnce(new Error('Semantic index unavailable'))
    await wrapper.get('.similar-issue-ai__button').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role=alert]').text()).toContain('Semantic index unavailable')
    expect(wrapper.get('.tag-button--primary').attributes('disabled')).toBeDefined()
    await wrapper.get('[role=alert] button').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role=alert]').exists()).toBe(false)
    expect(wrapper.text()).toContain('1 similar issue')
  })
  it('ignores a superseded request and cancels reads on dismissal', async () => {
    let resolve!: (value: Awaited<ReturnType<typeof searchDataIssueCandidates>>) => void
    vi.mocked(searchDataIssueCandidates).mockReturnValueOnce(
      new Promise((done) => {
        resolve = done
      }),
    )
    const wrapper = open()
    await flushPromises()
    const oldSignal = vi.mocked(searchDataIssueCandidates).mock.calls[0][4]!
    await wrapper.get('input[type=checkbox]').setValue(false)
    await flushPromises()
    expect(oldSignal.aborted).toBe(true)
    resolve({
      items: [{ ...candidate, id: 99, title: 'Stale confidential issue' }],
      checked: 1,
      total: 1,
      nextOffset: null,
    })
    await flushPromises()
    expect(wrapper.text()).not.toContain('Stale confidential issue')
    const activeSignal = vi.mocked(searchDataIssueCandidates).mock.calls[1][4]!
    wrapper.unmount()
    expect(activeSignal.aborted).toBe(true)
  })
})
