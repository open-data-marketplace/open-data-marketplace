import {
  computed,
  getCurrentInstance,
  onBeforeUnmount,
  shallowRef,
  watch,
  type ComputedRef,
} from 'vue'

// A single confirmation coordinates nested editors without persisting potentially sensitive form contents.
interface DraftGuard {
  dirty: ComputedRef<boolean>
  busy: () => boolean
  accept: () => void
  root: () => Element | null
}
const guards = shallowRef<DraftGuard[]>([])
interface Decision {
  resolve: (discard: boolean) => void
  trigger: Element | null
}
export const unsavedDecision = shallowRef<Decision | null>(null)
export const hasUnsavedChanges = computed(() => guards.value.some((guard) => guard.dirty.value))

// Recovery owns the topmost dialog. Cancel outstanding continuations without accepting a draft.
export let navigationLocked = false
export function setNavigationLocked(locked: boolean) {
  navigationLocked = locked
  if (locked) resolveUnsavedDecision(false)
}

export function draftSnapshot(value: unknown): string {
  // Stable object keys and empty rich-text normalization avoid warnings for unchanged/default values.
  const normalize = (item: unknown): unknown => {
    if (typeof item === 'string') {
      const text = item.trim()
      return /<[^>]+>/.test(text) && !text.replace(/<[^>]*>|&nbsp;|\s/g, '') ? '' : text
    }
    if (Array.isArray(item)) return item.map(normalize)
    if (item instanceof Set) return [...item].map(normalize).sort()
    if (item instanceof Map)
      return [...item].sort(([a], [b]) => String(a).localeCompare(String(b))).map(normalize)
    if (item && typeof item === 'object')
      return Object.fromEntries(
        Object.entries(item)
          .sort(([a], [b]) => a.localeCompare(b))
          .map(([key, value]) => [key, normalize(value)]),
      )
    return item
  }
  return JSON.stringify(normalize(value))
}

export function resolveUnsavedDecision(discard: boolean) {
  // Escape or Continue editing restores focus to the control that attempted to leave the form.
  const decision = unsavedDecision.value
  if (!decision) return
  unsavedDecision.value = null
  decision.resolve(discard)
  if (!discard && decision.trigger instanceof HTMLElement && decision.trigger.isConnected)
    decision.trigger.focus()
}

export async function requestUnsavedAction(
  action: () => void,
  selected: DraftGuard[] | Element = guards.value,
  acceptDiscard = true,
): Promise<boolean> {
  // One pending decision owns its continuation; repeated clicks never stack confirmations or replay actions.
  if (navigationLocked || unsavedDecision.value) return false
  const candidates =
    selected instanceof Element
      ? guards.value.filter((guard) => {
          const root = guard.root()
          return root && selected.contains(root)
        })
      : selected
  const dirty = candidates.filter((guard) => guard.dirty.value)
  if (dirty.some((guard) => guard.busy())) return false
  if (dirty.length) {
    const discard = await new Promise<boolean>((resolve) => {
      unsavedDecision.value = { resolve, trigger: document.activeElement }
    })
    if (!discard || navigationLocked) return false
    if (acceptDiscard) for (const guard of dirty) guard.accept()
  }
  action()
  return true
}

function warnBeforeUnload(event: BeforeUnloadEvent) {
  // Browsers own refresh/close messaging; application dialogs cannot replace the native unload warning.
  if (hasUnsavedChanges.value) {
    event.preventDefault()
    event.returnValue = ''
  }
}

export function useUnsavedChanges(
  snapshot: () => unknown,
  options: { ready?: () => boolean; busy?: () => boolean } = {},
) {
  // Initial API values establish a clean baseline before an editor can become dirty.
  const serialize = () => draftSnapshot(snapshot())
  const instance = getCurrentInstance()
  const baseline = shallowRef(serialize())
  const ready = options.ready ?? (() => true)
  watch(
    ready,
    () => {
      baseline.value = serialize()
    },
    { flush: 'sync' },
  )
  watch(
    serialize,
    (value) => {
      if (!ready()) baseline.value = value
    },
    { flush: 'sync' },
  )
  const dirty = computed(() => ready() && serialize() !== baseline.value)
  const markSaved = () => {
    baseline.value = serialize()
  }
  const guard: DraftGuard = {
    dirty,
    busy: options.busy ?? (() => false),
    accept: markSaved,
    root: () => (instance?.proxy?.$el instanceof Element ? instance.proxy.$el : null),
  }
  if (!guards.value.length) window.addEventListener('beforeunload', warnBeforeUnload)
  guards.value = [...guards.value, guard]
  onBeforeUnmount(() => {
    // Unmounted editors cannot retain listeners, user text or pending close requests.
    guards.value = guards.value.filter((item) => item !== guard)
    if (!guards.value.length) {
      window.removeEventListener('beforeunload', warnBeforeUnload)
      resolveUnsavedDecision(false)
    }
  })
  return {
    dirty,
    markSaved,
    run: (action: () => void) => requestUnsavedAction(action, [guard]),
    // Recovery and replacement may fail: keep the old dirty model until its replacement actually succeeds.
    confirm: (action: () => void) => requestUnsavedAction(action, [guard], false),
  }
}
