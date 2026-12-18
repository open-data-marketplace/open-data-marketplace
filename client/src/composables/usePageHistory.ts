import { inject, type InjectionKey } from 'vue'

// Pages report local URL edits without changing the route props that initialize their forms.
export const pageHistoryChanged: InjectionKey<(hash: string, position?: number) => void> =
  Symbol('pageHistoryChanged')

export function historyPosition(): number | undefined {
  // Native indices also cover direct hash navigation outside the shell.
  return window.navigation?.currentEntry?.index ?? window.history.state?.marketplacePosition
}

export function replaceSessionDestination(url: string | URL) {
  // A redirect keeps the same Back/Forward position, but no previous page or account fields.
  const marketplacePosition = historyPosition()
  window.history.replaceState(marketplacePosition == null ? null : { marketplacePosition }, '', url)
}

export function usePageHistory() {
  // Standalone pages can still update the URL without a surrounding workspace.
  const changed = inject(pageHistoryChanged, null)
  return {
    replace(hash: string) {
      // Filters and saved draft identifiers belong to the current entry.
      window.history.replaceState(window.history.state, '', hash)
      changed?.(hash)
    },
    push(hash: string) {
      // A submitted search creates one new destination for Back and Forward.
      const position = (historyPosition() ?? 0) + 1
      window.history.pushState({ ...window.history.state, marketplacePosition: position }, '', hash)
      changed?.(hash, position)
    },
  }
}
