import { afterEach, describe, expect, it, vi } from 'vitest'
import { ref } from 'vue'
import { actionDecision, confirmAction, resolveActionDecision } from './useActionConfirmation'
import { unsavedDecision, resolveUnsavedDecision, setNavigationLocked } from './useUnsavedChanges'
import { useConfirmedDeletion } from './useConfirmedDeletion'

afterEach(() => {
  // Decisions never leak into the next user's workflow or the next test.
  setNavigationLocked(false)
  resolveActionDecision(false)
  resolveUnsavedDecision(false)
  document.body.replaceChildren()
})
describe('shared action decisions', () => {
  it('cannot stack an action confirmation over session recovery', async () => {
    // A background workflow must receive a cancellation without presenting another modal.
    setNavigationLocked(true)
    expect(await confirmAction('Delete this item?')).toBe(false)
    expect(actionDecision.value).toBeNull()
  })
  it('allows a non-destructive approval confirmation without changing deletion defaults', async () => {
    // Approval and save confirmations share modal behavior while retaining a different semantic action style.
    const approval = confirmAction(
      'Approve this immutable Product scope?',
      'Approve my scope',
      false,
    )
    expect(actionDecision.value?.danger).toBe(false)
    resolveActionDecision(true)
    expect(await approval).toBe(true)
    const deletion = confirmAction('Delete this item?')
    expect(actionDecision.value?.danger).toBe(true)
    resolveActionDecision(false)
    expect(await deletion).toBe(false)
  })
  it('keeps one decision and returns focus to its initiating control', async () => {
    // Double clicks cannot queue another destructive action behind the visible confirmation.
    const trigger = document.createElement('button')
    document.body.append(trigger)
    trigger.focus()
    const decision = confirmAction('Remove the link?', 'Remove link')
    expect(await confirmAction('Delete something else?')).toBe(false)
    expect(actionDecision.value?.label).toBe('Remove link')
    resolveActionDecision(false)
    expect(await decision).toBe(false)
    expect(document.activeElement).toBe(trigger)
  })
  it('gives unsaved work priority over destructive decisions', async () => {
    // A draft decision must not compete with another modal or silently authorize a write.
    unsavedDecision.value = { trigger: null, resolve: vi.fn() }
    expect(await confirmAction('Delete?')).toBe(false)
    expect(actionDecision.value).toBeNull()
  })
  it('retains records on failure and announces success only after persistence', async () => {
    // An explicit confirmation is still not a successful backend operation.
    const record = { id: 7, name: 'Customer' }
    const records = ref([record])
    const persist = vi
      .fn()
      .mockRejectedValueOnce(new Error('Still referenced.'))
      .mockResolvedValueOnce(undefined)
    const state = useConfirmedDeletion(records, persist, (item) => item.name)
    const first = state.remove(record)
    await state.remove(record)
    expect(persist).not.toHaveBeenCalled()
    resolveActionDecision(true)
    await first
    expect(records.value).toEqual([record])
    expect(state.deleteError.value).toBe('Still referenced.')
    expect(state.deleteSuccess.value).toBe('')
    const retry = state.remove(record)
    resolveActionDecision(true)
    await retry
    expect(records.value).toEqual([])
    expect(state.deleteSuccess.value).toBe('Deleted Customer.')
    expect(persist).toHaveBeenCalledTimes(2)
  })
})
