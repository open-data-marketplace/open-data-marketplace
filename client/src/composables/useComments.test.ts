import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, ref } from 'vue'
import { afterEach, expect, it, vi } from 'vitest'
import { useComments } from './useComments'
import * as api from '../services/commentsApi'
import type { Comment, CommentPage } from '../services/commentsApi'

vi.mock('../services/commentsApi', () => ({
  listComments: vi.fn(),
  listReplies: vi.fn(),
  createComment: vi.fn(),
  editComment: vi.fn(),
  deleteComment: vi.fn(),
  getComment: vi.fn(),
}))
const parent: Comment = {
  id: 1,
  entity_type: 'data_asset',
  entity_id: 42,
  parent_id: null,
  author_id: 7,
  author_name: 'Jane Smith',
  body: 'Which refresh schedule applies?',
  created_at: '2026-10-20T10:00:00',
  updated_at: '2026-10-20T10:00:00',
  row_version: 1,
  deleted_at: null,
  reply_count: 0,
  edited: false,
  can_edit: true,
  can_delete: true,
  can_reply: true,
}
function page(items: Comment[]): CommentPage {
  // Fixtures keep body versions separate from the independent immediate-reply count.
  return {
    items,
    total: 2,
    comment_count: 2,
    can_post: true,
    viewer_id: 7,
    viewer_name: 'Jane Smith',
  }
}
afterEach(() => vi.resetAllMocks())

it('retains new replies when an older page or reload arrives with the same parent body version', async () => {
  // Posting a reply does not advance its parent's row_version, so version-only merging loses the reply count.
  vi.mocked(api.listComments).mockResolvedValueOnce(page([parent]))
  let discussion!: ReturnType<typeof useComments>
  const wrapper = mount(
    defineComponent({
      setup() {
        discussion = useComments(ref('data_asset' as const), ref(42))
        return () => null
      },
    }),
  )
  try {
    await flushPromises()
    let finish!: (value: CommentPage) => void
    vi.mocked(api.listComments).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve
        }),
    )
    const pending = discussion.load()
    vi.mocked(api.createComment).mockResolvedValue({ ...parent, id: 2, parent_id: 1 })
    await discussion.post('The source refreshes every five minutes.', discussion.roots.items[0])
    expect(discussion.roots.items[0].reply_count).toBe(1)
    finish(page([parent]))
    await pending
    expect(discussion.roots.items[0].reply_count).toBe(1)
    vi.mocked(api.getComment).mockResolvedValue(parent)
    await discussion.reload(parent)
    expect(discussion.roots.items[0].reply_count).toBe(1)
    let finishReload!: (value: Comment) => void
    vi.mocked(api.getComment).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finishReload = resolve
        }),
    )
    const pendingReload = discussion.reload(parent)
    vi.mocked(api.editComment).mockResolvedValue({
      ...parent,
      body: 'Updated question',
      row_version: 2,
      reply_count: 1,
    })
    await discussion.edit(discussion.roots.items[0], 'Updated question')
    finishReload(parent)
    await pendingReload
    expect(discussion.roots.items[0].body).toBe('Updated question')
    expect(discussion.roots.items[0].row_version).toBe(2)
    expect(discussion.roots.items[0].reply_count).toBe(1)
  } finally {
    wrapper.unmount()
  }
})
