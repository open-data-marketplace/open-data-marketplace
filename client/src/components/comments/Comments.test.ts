import { resolveUnsavedDecision, unsavedDecision } from '../../composables/useUnsavedChanges'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import CommentsSection from './CommentsSection.vue'
import * as api from '../../services/commentsApi'
import { ApiError } from '../../services/auth'
import type { Comment, CommentPage, EntityType } from '../../services/commentsApi'

vi.mock('../../services/commentsApi', async (original) => ({
  ...(await original<typeof import('../../services/commentsApi')>()),
  listComments: vi.fn(),
  listReplies: vi.fn(),
  createComment: vi.fn(),
  editComment: vi.fn(),
  deleteComment: vi.fn(),
  getComment: vi.fn(),
}))
const row: Comment = {
  id: 1,
  entity_type: 'data_asset',
  entity_id: 42,
  parent_id: null,
  author_id: 7,
  author_name: 'Jane Smith',
  body: 'Can we confirm the refresh frequency?',
  created_at: '2026-10-20T10:00:00',
  updated_at: '2026-10-20T10:00:00',
  deleted_at: null,
  row_version: 1,
  reply_count: 0,
  edited: false,
  can_edit: true,
  can_reply: true,
  can_delete: true,
}
const child: Comment = {
  ...row,
  id: 2,
  parent_id: 1,
  author_id: 9,
  author_name: 'Mark de Vries',
  body: 'Every five minutes.',
  can_edit: false,
}
function page(items: Comment[] = [row], total = items.length): CommentPage {
  // Response fixtures contain only the generated contract, including authoritative allowed actions.
  return {
    items,
    total,
    comment_count: total,
    can_post: true,
    viewer_id: 7,
    viewer_name: 'Jane Smith',
  }
}
const wrappers: VueWrapper[] = []
function render(type: EntityType = 'data_asset') {
  // Mount the real recursive thread and composer components within their scoped discussion store.
  const wrapper = mount(CommentsSection, {
    props: { entityType: type, entityId: 42 },
    attachTo: document.body,
  })
  wrappers.push(wrapper)
  return wrapper
}
function button(wrapper: VueWrapper, text: string) {
  // Named actions keep interaction assertions tied to the controls readers actually use.
  const found = wrapper.findAll('button').find((element) => element.text() === text)
  if (!found) throw new Error(`Missing button ${text}`)
  return found
}
beforeEach(() => {
  // Native dialogs are exercised in Playwright; this DOM shim preserves their component lifecycle here.
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    value() {
      this.setAttribute('open', '')
    },
  })
  Object.defineProperty(HTMLDialogElement.prototype, 'close', {
    configurable: true,
    value() {
      this.removeAttribute('open')
    },
  })
  vi.mocked(api.listComments).mockResolvedValue(page())
  vi.mocked(api.listReplies).mockResolvedValue(page([child]))
  vi.mocked(api.createComment).mockResolvedValue({ ...row, id: 3, body: 'A new question' })
  vi.mocked(api.editComment).mockResolvedValue({
    ...row,
    body: 'Updated question',
    edited: true,
    row_version: 2,
  })
  vi.mocked(api.deleteComment).mockResolvedValue({
    ...row,
    body: null,
    deleted_at: '2026-10-24T12:00:00',
    row_version: 2,
    can_edit: false,
    can_reply: false,
    can_delete: false,
  })
  vi.mocked(api.getComment).mockResolvedValue({
    ...row,
    body: 'A competing saved edit',
    row_version: 2,
    edited: true,
  })
})
afterEach(() => {
  for (const wrapper of wrappers.splice(0)) wrapper.unmount()
  vi.clearAllMocks()
})

describe('shared Comments section', () => {
  it.each<EntityType>([
    'data_asset',
    'data_product',
    'business_term',
    'use_case',
    'critical_data_element',
  ])('loads the shared section for %s', async (type) => {
    const wrapper = render(type)
    await flushPromises()
    expect(api.listComments).toHaveBeenCalledWith(type, 42, 0, expect.any(AbortSignal))
    expect(wrapper.get('h2').text()).toBe('Comments (1)')
    expect(wrapper.text()).toContain(row.body)
    expect(wrapper.get('time').attributes('datetime')).toBe('2026-10-20T10:00:00Z')
    expect(api.listReplies).not.toHaveBeenCalled()
  })
  it('shows an empty state with an allowed Add action', async () => {
    vi.mocked(api.listComments).mockResolvedValue(page([]))
    const wrapper = render()
    await flushPromises()
    expect(wrapper.text()).toContain('No comments yet. Start the conversation.')
    expect(button(wrapper, 'Add comment').exists()).toBe(true)
  })
  it('fails closed when posting is not permitted', async () => {
    vi.mocked(api.listComments).mockResolvedValue({ ...page(), can_post: false })
    const wrapper = render()
    await flushPromises()
    expect(wrapper.findAll('button').some((item) => item.text() === 'Add comment')).toBe(false)
  })
  it('renders loading and retryable API failures', async () => {
    vi.mocked(api.listComments).mockRejectedValueOnce(new Error('Temporarily unavailable'))
    const wrapper = render()
    expect(wrapper.text()).toContain('Loading comments')
    expect(wrapper.get('h2').text()).toBe('Comments')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Temporarily unavailable')
    await button(wrapper, 'Retry comments').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain(row.body)
  })
  it('focuses, cancels and restores focus without writing', async () => {
    const wrapper = render()
    await flushPromises()
    const add = button(wrapper, 'Add comment')
    await add.trigger('click')
    await flushPromises()
    expect(document.activeElement).toBe(wrapper.get('textarea').element)
    await wrapper.get('textarea').setValue('An unsaved question')
    await button(wrapper, 'Cancel').trigger('click')
    expect(unsavedDecision.value).not.toBeNull()
    resolveUnsavedDecision(true)
    await flushPromises()
    expect(wrapper.find('textarea').exists()).toBe(false)
    expect(document.activeElement).toBe(add.element)
    expect(api.createComment).not.toHaveBeenCalled()
  })
  it('posts inline and updates roots and counts without refetching the whole page', async () => {
    const wrapper = render()
    await flushPromises()
    await button(wrapper, 'Add comment').trigger('click')
    await wrapper.get('textarea').setValue('  A new question  ')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.createComment).toHaveBeenCalledWith('data_asset', 42, 'A new question', null)
    expect(wrapper.text()).toContain('A new question')
    expect(wrapper.get('h2').text()).toBe('Comments (2)')
    expect(wrapper.find('form').exists()).toBe(false)
    expect(api.listComments).toHaveBeenCalledTimes(1)
  })
  it('preserves entered text after a submission or authorization failure', async () => {
    vi.mocked(api.createComment).mockRejectedValue(new ApiError('Permission changed', 403))
    const wrapper = render()
    await flushPromises()
    await button(wrapper, 'Add comment').trigger('click')
    await wrapper.get('textarea').setValue('Keep my draft')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('textarea').element.value).toBe('Keep my draft')
    expect(wrapper.get('[role="alert"]').text()).toContain('Your draft is kept')
    expect(wrapper.get('h2').text()).toBe('Comments (1)')
  })
  it('validates empty and oversized comments with a visible character count', async () => {
    const wrapper = render()
    await flushPromises()
    await button(wrapper, 'Add comment').trigger('click')
    expect(button(wrapper, 'Post comment').attributes('disabled')).toBeDefined()
    await wrapper.get('textarea').setValue('x'.repeat(5001))
    expect(wrapper.text()).toContain('5001 / 5000')
    expect(button(wrapper, 'Post comment').attributes('disabled')).toBeDefined()
    await wrapper.get('textarea').setValue('x'.repeat(5000))
    expect(button(wrapper, 'Post comment').attributes('disabled')).toBeUndefined()
  })
  it('blocks duplicate submissions and cancellation during a pending post', async () => {
    let complete!: (comment: Comment) => void
    vi.mocked(api.createComment).mockImplementation(
      () =>
        new Promise((resolve) => {
          complete = resolve
        }),
    )
    const wrapper = render()
    await flushPromises()
    await button(wrapper, 'Add comment').trigger('click')
    await wrapper.get('textarea').setValue('Waiting for server')
    await wrapper.get('form').trigger('submit')
    await wrapper.get('form').trigger('submit')
    expect(api.createComment).toHaveBeenCalledTimes(1)
    expect(button(wrapper, 'Cancel').attributes('disabled')).toBeDefined()
    complete({ ...row, id: 3 })
    await flushPromises()
  })
  it('loads replies on demand and preserves nested child pages', async () => {
    vi.mocked(api.listComments).mockResolvedValue(page([{ ...row, reply_count: 1 }]))
    vi.mocked(api.listReplies)
      .mockResolvedValueOnce(page([{ ...child, reply_count: 1 }]))
      .mockResolvedValueOnce(page([{ ...child, id: 4, parent_id: 2, body: 'A deeper answer' }]))
    const wrapper = render()
    await flushPromises()
    await button(wrapper, 'View 1 reply').trigger('click')
    await flushPromises()
    await button(wrapper, 'View 1 reply').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('A deeper answer')
    expect(api.listReplies).toHaveBeenNthCalledWith(2, 2, 0, expect.any(AbortSignal))
    expect(wrapper.findAll('.comment-thread--nested')).toHaveLength(2)
  })
  it('posts to a collapsed long thread without skipping its oldest replies', async () => {
    vi.mocked(api.listComments).mockResolvedValue(page([{ ...row, reply_count: 12 }]))
    vi.mocked(api.createComment).mockResolvedValue({ ...child, id: 20, body: 'New answer' })
    const wrapper = render()
    await flushPromises()
    await button(wrapper, 'Reply').trigger('click')
    await wrapper.get('textarea').setValue('New answer')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(api.createComment).toHaveBeenCalledWith('data_asset', 42, 'New answer', 1)
    expect(wrapper.text()).toContain('New answer')
    await button(wrapper, 'Load more replies').trigger('click')
    await flushPromises()
    expect(api.listReplies).toHaveBeenCalledWith(1, 0, expect.any(AbortSignal))
  })
  it('edits own content inline, cancels without changes, and shows the edited indicator', async () => {
    const wrapper = render()
    await flushPromises()
    await button(wrapper, 'Edit').trigger('click')
    expect(wrapper.get('textarea').element.value).toBe(row.body)
    await wrapper.get('textarea').setValue('Cancelled edit')
    await button(wrapper, 'Cancel').trigger('click')
    expect(unsavedDecision.value).not.toBeNull()
    resolveUnsavedDecision(true)
    await flushPromises()
    expect(wrapper.text()).toContain(row.body)
    expect(api.editComment).not.toHaveBeenCalled()
    await button(wrapper, 'Edit').trigger('click')
    await wrapper.get('textarea').setValue('Updated question')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('Updated question')
    expect(wrapper.text()).toContain('(edited)')
  })
  it('does not offer editing another author even if a response incorrectly allows it', async () => {
    vi.mocked(api.listComments).mockResolvedValue(
      page([{ ...child, parent_id: null, can_edit: true }]),
    )
    const wrapper = render()
    await flushPromises()
    expect(wrapper.findAll('button').some((item) => item.text() === 'Edit')).toBe(false)
  })
  it('retains stale drafts and explicitly reloads the saved version', async () => {
    vi.mocked(api.editComment).mockRejectedValue(new ApiError('Comment changed', 409))
    const wrapper = render()
    await flushPromises()
    await button(wrapper, 'Edit').trigger('click')
    await wrapper.get('textarea').setValue('My retained draft')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('textarea').element.value).toBe('My retained draft')
    expect(wrapper.get('[role="alert"]').text()).toContain('Comment changed')
    await button(wrapper, 'Discard draft and reload saved version').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('A competing saved edit')
    expect(wrapper.find('textarea').exists()).toBe(false)
  })
  it('confirms moderation and preserves expanded replies beneath the placeholder', async () => {
    vi.mocked(api.listComments).mockResolvedValue(page([{ ...row, reply_count: 1 }]))
    vi.mocked(api.deleteComment).mockResolvedValue({
      ...row,
      reply_count: 1,
      body: null,
      deleted_at: '2026-10-24T12:00:00',
      can_edit: false,
      can_reply: false,
      can_delete: false,
    })
    const wrapper = render()
    await flushPromises()
    await button(wrapper, 'View 1 reply').trigger('click')
    await flushPromises()
    await button(wrapper, 'Delete comment').trigger('click')
    await flushPromises()
    expect(wrapper.get('dialog').text()).toContain('all existing replies will be preserved')
    expect(api.deleteComment).not.toHaveBeenCalled()
    const confirm = wrapper
      .get('dialog')
      .findAll('button')
      .find((item) => item.text() === 'Delete comment')!
    await confirm.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('This comment was deleted.')
    expect(wrapper.text()).toContain(child.body)
    expect(wrapper.text()).not.toContain(row.body)
  })
  it('does not offer moderation when server permissions deny it', async () => {
    vi.mocked(api.listComments).mockResolvedValue(page([{ ...row, can_delete: false }]))
    const wrapper = render()
    await flushPromises()
    expect(wrapper.find('details').exists()).toBe(false)
  })
  it('loads more root pages with stable IDs and no duplicate rows', async () => {
    vi.mocked(api.listComments)
      .mockResolvedValueOnce(page([row], 2))
      .mockResolvedValueOnce(page([{ ...row, id: 3, body: 'Older conversation' }], 2))
    const wrapper = render()
    await flushPromises()
    await button(wrapper, 'Load more comments').trigger('click')
    await flushPromises()
    expect(api.listComments).toHaveBeenLastCalledWith('data_asset', 42, 1, expect.any(AbortSignal))
    expect(wrapper.findAll('.comment-roots > article')).toHaveLength(2)
  })
})

it('shows a bounded loading state while a child page is pending', async () => {
  // A slow first reply request must remain visibly loading after its disclosure expands.
  vi.mocked(api.listComments).mockResolvedValue(page([{ ...row, reply_count: 1 }]))
  let complete!: (page: CommentPage) => void
  vi.mocked(api.listReplies).mockImplementation(
    () =>
      new Promise((resolve) => {
        complete = resolve
      }),
  )
  const wrapper = render()
  await flushPromises()
  await button(wrapper, 'View 1 reply').trigger('click')
  expect(button(wrapper, 'Loading replies…').attributes('disabled')).toBeDefined()
  complete(page([child]))
  await flushPromises()
  expect(wrapper.text()).toContain(child.body)
})

describe('shared human and External Agent authorship', () => {
  it('uses normalized names, the existing avatar, and a subtle agent badge without human edit controls', async () => {
    const agent: Comment = {
      ...row,
      id: 11,
      author_id: null,
      author_agent_id: 7,
      author_name: 'Legacy agent label',
      author: { type: 'agent', id: 7, display_name: 'Data Quality Agent' },
      // Even an incorrectly permissive legacy flag cannot make a human the owner of an agent comment.
      can_edit: true,
      body: '<script>untrusted comment text</script>',
    }
    vi.mocked(api.listComments).mockResolvedValue(page([row, agent]))
    const wrapper = render('data_issue')
    await flushPromises()
    const thread = wrapper.get('[data-comment-id="11"]')
    expect(thread.text()).toContain('Data Quality Agent')
    expect(thread.text()).not.toContain('Legacy agent label')
    expect(thread.get('.owner-avatar').text()).toBe('DQ')
    expect(thread.get('.comment-author-badge').text()).toBe('AI Agent')
    expect(thread.find('script').exists()).toBe(false)
    expect(thread.text()).toContain('<script>untrusted comment text</script>')
    expect(thread.findAll('button').some((button) => button.text() === 'Edit')).toBe(false)
    expect(
      wrapper
        .get('[data-comment-id="1"]')
        .findAll('button')
        .some((button) => button.text() === 'Edit'),
    ).toBe(true)
  })

  it('keeps replies between different author types in the existing thread', async () => {
    const agent: Comment = {
      ...child,
      author_id: null,
      author_agent_id: 8,
      author: { type: 'agent', id: 8, display_name: 'Data Quality Agent' },
      author_name: 'Data Quality Agent',
    }
    vi.mocked(api.listComments).mockResolvedValue(page([{ ...row, reply_count: 1 }]))
    vi.mocked(api.listReplies).mockResolvedValue(page([agent]))
    const wrapper = render('data_issue')
    await flushPromises()
    await button(wrapper, 'View 1 reply').trigger('click')
    await flushPromises()
    expect(wrapper.get('[data-comment-id="2"]').classes()).toContain('comment-thread--nested')
    expect(wrapper.get('[data-comment-id="2"] .comment-author-badge').text()).toBe('AI Agent')
    expect(wrapper.get('[data-comment-id="1"] > .comment-item strong').text()).toBe('Jane Smith')
  })
})
