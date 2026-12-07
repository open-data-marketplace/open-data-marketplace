import { anonymousVisitor } from '../services/accessState'
import { computed, onBeforeUnmount, reactive, ref, watch, type InjectionKey, type Ref } from 'vue'
import {
  createComment,
  deleteComment,
  editComment,
  getComment,
  listComments,
  listReplies,
  type Comment,
  type EntityType,
} from '../services/commentsApi'

type PageState = {
  items: Comment[]
  total: number
  loaded: number
  loading: boolean
  error: string
}
export type CommentsContext = ReturnType<typeof useComments>
export const commentsKey: InjectionKey<CommentsContext> = Symbol('entity-comments')

export function useComments(
  entityType: Readonly<Ref<EntityType>>,
  entityId: Readonly<Ref<number>>,
) {
  // Each mounted detail page owns its discussion and expanded-child cache; nothing leaks across entities.
  const emptyPage = (): PageState => ({ items: [], total: 0, loaded: 0, loading: false, error: '' })
  const roots = reactive(emptyPage())
  const replies = reactive(new Map<number, PageState>())
  const viewer = reactive({ id: 0, name: '', canPost: false })
  const count = ref(0)
  const notice = ref('')
  const controllers = new Map<number, AbortController>()
  let generation = 0
  let mutations = 0
  function pageFor(parentId: number) {
    // Reuse a stable child page when an unrelated comment is edited or moderated.
    if (!replies.has(parentId)) replies.set(parentId, emptyPage())
    return replies.get(parentId)!
  }
  function mergeComment(saved: Comment | undefined, incoming: Comment): Comment {
    // Replies do not advance the parent's body version; delayed reads must preserve both independent changes.
    const latest = saved && saved.row_version > incoming.row_version ? saved : incoming
    return { ...latest, reply_count: Math.max(saved?.reply_count ?? 0, incoming.reply_count) }
  }
  function merge(items: Comment[], incoming: Comment[], newest: boolean) {
    // Stable identities prevent duplicate pages while independent counters survive out-of-order responses.
    const result = new Map(items.map((item) => [item.id, item]))
    for (const item of incoming) result.set(item.id, mergeComment(result.get(item.id), item))
    return [...result.values()].sort((a, b) => {
      const order = a.created_at.localeCompare(b.created_at) || a.id - b.id
      return newest ? -order : order
    })
  }
  async function load(parent: Comment | null = null) {
    // Requests fetch only the next bounded page; repeated rapid clicks share the in-flight state.
    const state = parent ? pageFor(parent.id) : roots
    if (state.loading) return
    const key = parent?.id ?? 0
    const current = generation
    const reviewedChanges = mutations
    const controller = new AbortController()
    controllers.set(key, controller)
    state.loading = true
    state.error = ''
    try {
      const page = parent
        ? await listReplies(parent.id, state.loaded, controller.signal)
        : await listComments(entityType.value, entityId.value, state.loaded, controller.signal)
      if (current !== generation) return
      state.items = merge(state.items, page.items, parent === null)
      state.total = Math.max(state.total, page.total)
      state.loaded = parent ? state.loaded + page.items.length : state.items.length
      if (reviewedChanges === mutations) count.value = page.comment_count
      viewer.id = page.viewer_id
      viewer.name = page.viewer_name
      viewer.canPost = page.can_post
    } catch (caught) {
      if (current === generation && !controller.signal.aborted)
        state.error = caught instanceof Error ? caught.message : 'Unable to load comments.'
    } finally {
      if (current === generation) state.loading = false
      if (controllers.get(key) === controller) controllers.delete(key)
    }
  }
  function replace(comment: Comment) {
    // Mutations replace only the saved identity, preserving expanded descendants and discussion position.
    for (const state of [roots, ...replies.values()]) {
      const index = state.items.findIndex((item) => item.id === comment.id)
      if (index >= 0) state.items[index] = mergeComment(state.items[index], comment)
    }
  }
  async function post(body: string, parent: Comment | null = null) {
    // A successful response is committed; update local counts without risking a duplicate post on refresh failure.
    const current = generation
    const saved = await createComment(entityType.value, entityId.value, body, parent?.id ?? null)
    if (current !== generation) return
    mutations += 1
    const state = parent ? pageFor(parent.id) : roots
    if (parent) {
      const complete = state.loaded >= parent.reply_count
      state.items = merge(state.items, [saved], false)
      state.total = parent.reply_count + 1
      if (complete) state.loaded += 1
      replace({ ...parent, reply_count: parent.reply_count + 1 })
    } else {
      state.items = merge(state.items, [saved], true)
      state.total += 1
      state.loaded += 1
    }
    count.value += 1
    notice.value = parent ? 'Reply posted.' : 'Comment posted.'
  }
  async function edit(comment: Comment, body: string) {
    // Preserve the displayed version until the authoritative author-only edit succeeds.
    const current = generation
    const saved = await editComment(comment, body)
    if (current === generation) {
      mutations += 1
      replace(saved)
      notice.value = 'Comment updated.'
    }
  }
  async function moderate(comment: Comment, reason: string) {
    // Soft deletion keeps child pages and replaces only the moderated parent's body with its placeholder.
    const current = generation
    const saved = await deleteComment(comment, reason)
    if (current === generation) {
      mutations += 1
      replace(saved)
      count.value = Math.max(0, count.value - 1)
      notice.value = 'Comment removed from public view. Replies are preserved.'
    }
  }
  async function reload(comment: Comment) {
    // Reload is explicit because it replaces the version behind an author's retained draft.
    const current = generation
    const saved = await getComment(comment.id)
    if (current === generation) replace(saved)
  }
  function reset() {
    // Abort and clear state before another route's entity becomes visible.
    generation += 1
    for (const controller of controllers.values()) controller.abort()
    controllers.clear()
    Object.assign(roots, emptyPage())
    replies.clear()
    Object.assign(viewer, { id: 0, name: '', canPost: false })
    count.value = 0
    notice.value = ''
    if (!anonymousVisitor.value) void load()
  }
  watch([entityType, entityId], reset, { immediate: true })
  onBeforeUnmount(() => {
    // Discard late network responses after navigating away from the discussion.
    generation += 1
    for (const controller of controllers.values()) controller.abort()
  })
  return {
    roots,
    viewer,
    count,
    notice,
    pageFor,
    load,
    post,
    edit,
    moderate,
    reload,
    hasMore: computed(() => roots.loaded < roots.total),
  }
}
