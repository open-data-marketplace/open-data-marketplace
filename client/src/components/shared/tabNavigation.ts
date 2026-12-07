import { nextTick } from 'vue'

let cancelPendingFocus: (() => void) | undefined

function retainTabFocus(target: HTMLElement, tablist: Element, destination: string) {
  // Route renders can move or replace a tab, leaving focus on the document body in either case.
  if (!target.id || document.activeElement !== document.body) return
  const root = document.querySelector('main') ?? document.body
  const label = tablist.getAttribute('aria-label')
  const stop = () => {
    observer.disconnect()
    window.clearTimeout(timeout)
    document.removeEventListener('keydown', stop, true)
    document.removeEventListener('pointerdown', stop, true)
    if (cancelPendingFocus === stop) cancelPendingFocus = undefined
  }
  const restore = () => {
    if (window.location.hash !== destination || document.activeElement !== document.body) {
      stop()
      return
    }
    const replacement = document.getElementById(target.id)
    if (
      replacement?.matches('[role="tab"]:not(:disabled):not([aria-disabled="true"])') &&
      replacement.closest('[role="tablist"]')?.getAttribute('aria-label') === label
    ) {
      replacement.focus()
      if (document.activeElement === replacement) stop()
    }
  }
  const observer = new MutationObserver(restore)
  const timeout = window.setTimeout(stop, 10000)
  cancelPendingFocus = stop
  // Further user input takes priority over the earlier section's pending focus request.
  document.addEventListener('keydown', stop, true)
  document.addEventListener('pointerdown', stop, true)
  observer.observe(root, { childList: true, subtree: true })
  restore()
}

export function handleTabKeydown(event: KeyboardEvent): void {
  // Keep catalogue tab navigation inside its own widget and preserve browser shortcuts.
  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
  const current = event.currentTarget
  if (!(current instanceof HTMLElement)) return
  const tablist = current.closest('[role="tablist"]')
  if (!tablist) return

  // Unavailable sections never receive keyboard focus or accidental activation.
  const tabs = [...tablist.querySelectorAll<HTMLElement>('[role="tab"]')].filter(
    (tab) =>
      tab.closest('[role="tablist"]') === tablist &&
      !tab.matches(':disabled, [aria-disabled="true"]') &&
      !tab.closest('[hidden], [inert]'),
  )
  const index = tabs.indexOf(current)
  if (index < 0) return
  const next =
    event.key === 'Home'
      ? 0
      : event.key === 'End'
        ? tabs.length - 1
        : (index + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length
  const target = tabs[next]
  if (!target) return

  // Activate through the existing section action so Vue remains the owner of selected state.
  event.preventDefault()
  cancelPendingFocus?.()
  target.focus()
  target.click()
  const destination = window.location.hash
  void nextTick(() => retainTabFocus(target, tablist, destination))
}
