import { shallowRef } from 'vue'
import { navigationLocked, unsavedDecision } from './useUnsavedChanges'

interface ActionDecision {
  message: string
  danger: boolean
  label: string
  trigger: Element | null
  resolve: (accepted: boolean) => void
}
export const actionDecision = shallowRef<ActionDecision | null>(null)
export function confirmAction(message: string, label = 'Delete', danger = true): Promise<boolean> {
  // One explicit decision owns its action; repeated requests cannot stack dialogs or replay writes.
  if (navigationLocked || actionDecision.value || unsavedDecision.value)
    return Promise.resolve(false)
  return new Promise((resolve) => {
    actionDecision.value = { message, label, danger, trigger: document.activeElement, resolve }
  })
}
export function resolveActionDecision(accepted: boolean) {
  // Cancellation restores the initiating control; the caller retains ownership of its pending save/error.
  const decision = actionDecision.value
  if (!decision) return
  actionDecision.value = null
  if (decision.trigger instanceof HTMLElement && decision.trigger.isConnected)
    decision.trigger.focus()
  decision.resolve(accepted)
}
