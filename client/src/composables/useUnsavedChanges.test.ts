import { enableAutoUnmount, mount } from '@vue/test-utils'
import { defineComponent, nextTick, ref } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  draftSnapshot,
  hasUnsavedChanges,
  requestUnsavedAction,
  resolveUnsavedDecision,
  setNavigationLocked,
  unsavedDecision,
  useUnsavedChanges,
} from './useUnsavedChanges'

enableAutoUnmount(afterEach)
afterEach(() => {
  setNavigationLocked(false)
  resolveUnsavedDecision(false)
})
function editor(initial = { title: '', nested: { values: ['a'] } }) {
  // The model mirrors real entity fields; no input event alone makes an unchanged value dirty.
  const model = ref(initial),
    ready = ref(true),
    busy = ref(false)
  let guard!: ReturnType<typeof useUnsavedChanges>
  const wrapper = mount(
    defineComponent({
      setup() {
        guard = useUnsavedChanges(() => model.value, {
          ready: () => ready.value,
          busy: () => busy.value,
        })
        return () => null
      },
    }),
  )
  return { wrapper, model, ready, busy, guard }
}

describe('semantic draft protection', () => {
  it('cancels a pending departure and rejects new navigation until verification', async () => {
    // Recovery must preserve the dirty baseline and never replay a deferred departure.
    const { model, guard } = editor()
    const leave = vi.fn()
    model.value.title = 'Unpublished review'
    const pending = guard.run(leave)
    setNavigationLocked(true)
    expect(await pending).toBe(false)
    expect(await requestUnsavedAction(leave, [])).toBe(false)
    expect(await guard.run(leave)).toBe(false)
    expect(unsavedDecision.value).toBeNull()
    expect(guard.dirty.value).toBe(true)
    setNavigationLocked(false)
    expect(leave).not.toHaveBeenCalled()
    const resumed = guard.run(leave)
    resolveUnsavedDecision(true)
    expect(await resumed).toBe(true)
    expect(leave).toHaveBeenCalledTimes(1)
  })
  it('ignores key ordering, empty rich-text markup and unchanged normalization', () => {
    // API normalization and opening a dropdown are not meaningful edits.
    expect(draftSnapshot({ b: '<p><br></p>', a: ' title ' })).toBe(
      draftSnapshot({ a: 'title', b: '' }),
    )
    const state = editor()
    state.model.value.title = ' '
    expect(state.guard.dirty.value).toBe(false)
    state.model.value.nested.values.push('b')
    expect(state.guard.dirty.value).toBe(true)
    state.model.value.nested.values.pop()
    expect(state.guard.dirty.value).toBe(false)
  })
  it('hydrates initial API values without claiming a user edit', async () => {
    // Server-loaded values establish the edit baseline before controls become available.
    const state = editor()
    state.ready.value = false
    state.model.value.title = 'Loaded name'
    state.ready.value = true
    await nextTick()
    expect(state.guard.dirty.value).toBe(false)
    state.model.value.title = 'Changed name'
    expect(state.guard.dirty.value).toBe(true)
  })
  it('continues editing without losing values or replaying the close action', async () => {
    // Rejecting an attempted close keeps the same component and model in memory.
    const state = editor(),
      close = vi.fn()
    state.model.value.title = 'Important rationale'
    const attempt = state.guard.run(close)
    expect(unsavedDecision.value).not.toBeNull()
    resolveUnsavedDecision(false)
    expect(await attempt).toBe(false)
    expect(state.model.value.title).toBe('Important rationale')
    expect(state.guard.dirty.value).toBe(true)
    expect(close).not.toHaveBeenCalled()
  })
  it('discards only after explicit confirmation and coalesces repeated close attempts', async () => {
    // One confirmation owns one continuation even if Escape/Cancel is attempted repeatedly.
    const state = editor(),
      close = vi.fn()
    state.model.value.title = 'Changed'
    const first = state.guard.run(close)
    expect(await state.guard.run(close)).toBe(false)
    resolveUnsavedDecision(true)
    expect(await first).toBe(true)
    expect(close).toHaveBeenCalledTimes(1)
    expect(state.guard.dirty.value).toBe(false)
  })
  it('closes clean forms immediately and blocks dismissal while a dirty save is pending', async () => {
    // Saving cannot be interrupted by a second navigation action.
    const state = editor(),
      close = vi.fn()
    await state.guard.run(close)
    expect(close).toHaveBeenCalledTimes(1)
    state.model.value.title = 'Pending'
    state.busy.value = true
    expect(await state.guard.run(close)).toBe(false)
    expect(unsavedDecision.value).toBeNull()
    expect(close).toHaveBeenCalledTimes(1)
  })
  it('warns on native unload only while real unsaved changes exist', () => {
    // The browser owns its refresh/close warning and receives no form text.
    const state = editor()
    const clean = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(clean)
    expect(clean.defaultPrevented).toBe(false)
    state.model.value.title = 'Unsaved'
    const dirty = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(dirty)
    expect(dirty.defaultPrevented).toBe(true)
    state.guard.markSaved()
    const saved = new Event('beforeunload', { cancelable: true })
    window.dispatchEvent(saved)
    expect(saved.defaultPrevented).toBe(false)
  })
  it('keeps a confirmed recovery dirty until the replacement is successfully loaded', async () => {
    // Agreeing to reload is not evidence that the server returned a replacement; failure must retain protection.
    const state = editor(),
      recover = vi.fn()
    state.model.value.title = 'Still unsaved after an API failure'
    const attempt = state.guard.confirm(recover)
    resolveUnsavedDecision(true)
    await attempt
    expect(recover).toHaveBeenCalledOnce()
    expect(state.guard.dirty.value).toBe(true)
    expect(state.model.value.title).toBe('Still unsaved after an API failure')
    state.model.value.title = 'Actual server value'
    state.guard.markSaved()
    expect(state.guard.dirty.value).toBe(false)
  })
  it('guards global navigation and unregisters a departed editor', async () => {
    // Unmounted forms cannot leave stale prompts or personal draft listeners behind.
    const state = editor(),
      navigate = vi.fn()
    state.model.value.title = 'Unsaved'
    const attempt = requestUnsavedAction(navigate)
    resolveUnsavedDecision(false)
    await attempt
    expect(navigate).not.toHaveBeenCalled()
    state.wrapper.unmount()
    expect(hasUnsavedChanges.value).toBe(false)
    await requestUnsavedAction(navigate)
    expect(navigate).toHaveBeenCalledTimes(1)
  })
})
