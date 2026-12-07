import { defineComponent, h, onMounted, ref } from 'vue'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { blankCatalogEditor, useCatalogEditorSession } from './useCatalogEditorSession'
import { getCatalogEditor, saveCatalogEditor } from '../services/catalogReview'
import type { CatalogEditorRead } from '../services/generated/catalog_editor_read'

vi.mock('../services/catalogReview', () => ({
  getCatalogEditor: vi.fn(),
  saveCatalogEditor: vi.fn(),
}))
const wrappers: ReturnType<typeof mount>[] = []
async function setup() {
  // A mounted editor exercises the same debounce and lifetime hooks as the real worklist.
  const editor = ref(blankCatalogEditor()),
    base = ref(1),
    source = ref(21),
    policy = ref(54)
  let session!: ReturnType<typeof useCatalogEditorSession>
  const wrapper = mount(
    defineComponent({
      setup() {
        session = useCatalogEditorSession(
          () => source.value,
          () => policy.value,
          editor,
          base,
        )
        onMounted(() => void session.restore())
        return () => h('p', session.status.value)
      },
    }),
  )
  wrappers.push(wrapper)
  await flushPromises()
  return { session, editor, base, source, policy, wrapper }
}
beforeEach(() => {
  vi.useFakeTimers()
  vi.clearAllMocks()
  vi.mocked(getCatalogEditor).mockResolvedValue({
    revision: 0,
    base_policy_revision: 1,
    content: null,
  })
  vi.mocked(saveCatalogEditor).mockImplementation(async (_source, _policy, input) => ({
    revision: input.revision + 1,
    base_policy_revision: input.base_policy_revision,
    content: input.content ?? null,
  }))
})
afterEach(() => {
  wrappers.splice(0).forEach((wrapper) => wrapper.unmount())
  vi.useRealTimers()
})

describe('durable non-executable catalog editor', () => {
  it('acknowledges incomplete text only after persistence succeeds', async () => {
    const { session, editor } = await setup()
    let resolve!: (value: CatalogEditorRead) => void
    vi.mocked(saveCatalogEditor).mockReturnValueOnce(
      new Promise((done) => {
        resolve = done
      }),
    )
    editor.value.name = 'Unfinished'
    await vi.advanceTimersByTimeAsync(700)
    expect(session.status.value).toBe('Saving…')
    expect(session.pending.value).toBe(true)
    resolve({ revision: 1, base_policy_revision: 1, content: { name: 'Unfinished' } })
    await flushPromises()
    expect(session.status.value).toBe('Saved')
    expect(session.pending.value).toBe(false)
  })

  it('restores private editor content without creating executable rules', async () => {
    vi.mocked(getCatalogEditor).mockResolvedValue({
      revision: 4,
      base_policy_revision: 2,
      content: { name: 'Incomplete', expression: 'customer_[', domain: '' },
    })
    const { editor, base, session } = await setup()
    expect(editor.value.name).toBe('Incomplete')
    expect(editor.value.expression).toBe('customer_[')
    expect(base.value).toBe(2)
    expect(session.status.value).toBe('Saved')
    expect(saveCatalogEditor).not.toHaveBeenCalled()
  })

  it('retains exact expression whitespace through autosave', async () => {
    const { editor } = await setup()
    editor.value.expression = 'customer_data '
    await vi.advanceTimersByTimeAsync(700)
    expect(saveCatalogEditor).toHaveBeenLastCalledWith(
      21,
      54,
      expect.objectContaining({
        content: expect.objectContaining({ expression: 'customer_data ' }),
      }),
    )
    editor.value.expression = 'customer_data  '
    await vi.advanceTimersByTimeAsync(700)
    expect(saveCatalogEditor).toHaveBeenCalledTimes(2)
  })

  it('keeps newer keystrokes when an older autosave is acknowledged', async () => {
    const { editor, session } = await setup()
    let resolve!: (value: CatalogEditorRead) => void
    vi.mocked(saveCatalogEditor).mockReturnValueOnce(
      new Promise((done) => {
        resolve = done
      }),
    )
    editor.value.name = 'First'
    await vi.advanceTimersByTimeAsync(700)
    editor.value.name = 'Latest'
    resolve({ revision: 1, base_policy_revision: 1, content: { name: 'First' } })
    await flushPromises()
    expect(editor.value.name).toBe('Latest')
    expect(session.status.value).not.toBe('Saved')
    await vi.advanceTimersByTimeAsync(700)
    expect(session.status.value).toBe('Saved')
    expect(saveCatalogEditor).toHaveBeenLastCalledWith(
      21,
      54,
      expect.objectContaining({
        revision: 1,
        content: expect.objectContaining({ name: 'Latest' }),
      }),
    )
  })

  it('shows save failure, preserves text and supports retry', async () => {
    const { editor, session } = await setup()
    vi.mocked(saveCatalogEditor).mockRejectedValueOnce(new Error('Connection unavailable'))
    editor.value.name = 'Recover this text'
    await vi.advanceTimersByTimeAsync(700)
    expect(session.status.value).toBe('Save failed')
    expect(session.pending.value).toBe(true)
    expect(editor.value.name).toBe('Recover this text')
    expect(await session.flush()).toBe(true)
    expect(session.status.value).toBe('Saved')
  })

  it('ignores acknowledgements from the previous policy context', async () => {
    const { editor, policy, session } = await setup()
    let resolve!: (value: CatalogEditorRead) => void
    vi.mocked(saveCatalogEditor).mockReturnValueOnce(
      new Promise((done) => {
        resolve = done
      }),
    )
    editor.value.name = 'Previous policy'
    await vi.advanceTimersByTimeAsync(700)
    vi.mocked(getCatalogEditor).mockResolvedValue({
      revision: 8,
      base_policy_revision: 3,
      content: { name: 'New policy editor' },
    })
    policy.value = 99
    await flushPromises()
    resolve({ revision: 1, base_policy_revision: 1, content: { name: 'Previous policy' } })
    await flushPromises()
    expect(editor.value.name).toBe('New policy editor')
    expect(session.revision.value).toBe(8)
    expect(session.status.value).toBe('Saved')
  })

  it('discards only after the server acknowledges its editor revision', async () => {
    vi.mocked(getCatalogEditor).mockResolvedValue({
      revision: 3,
      base_policy_revision: 1,
      content: { name: 'Unfinished' },
    })
    const { editor, session } = await setup()
    expect(await session.discard()).toBe(true)
    expect(saveCatalogEditor).toHaveBeenLastCalledWith(21, 54, {
      revision: 3,
      base_policy_revision: 1,
      content: null,
    })
    expect(editor.value.name).toBe('')
    expect(session.revision.value).toBe(4)
  })
  it('retries a failed discard without losing the visible text before acknowledgement', async () => {
    vi.mocked(getCatalogEditor).mockResolvedValue({
      revision: 3,
      base_policy_revision: 1,
      content: { name: 'Keep until discarded' },
    })
    const { editor, session } = await setup()
    vi.mocked(saveCatalogEditor).mockRejectedValueOnce(new Error('Discard response lost'))
    expect(await session.discard()).toBe(false)
    expect(editor.value.name).toBe('Keep until discarded')
    expect(await session.flush()).toBe(true)
    expect(saveCatalogEditor).toHaveBeenLastCalledWith(21, 54, {
      revision: 3,
      base_policy_revision: 1,
      content: null,
    })
    expect(editor.value.name).toBe('')
  })
})
