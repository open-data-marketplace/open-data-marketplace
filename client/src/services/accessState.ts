import { readonly, ref } from 'vue'

// Anonymous is a distinct visitor state, never a synthetic User or platform role.
const anonymousState = ref(false)
export const anonymousVisitor = readonly(anonymousState)
const signInListeners = new Set<(returnTo?: string) => void>()

export function setAnonymousVisitor(value: boolean) {
  // Switching identity invalidates mounted page caches through App's account key.
  anonymousState.value = value
}

export function requestSignIn(returnTo?: string) {
  // Only deliberate protected actions request authentication; ordinary public reads never interrupt browsing.
  for (const listener of signInListeners) listener(returnTo)
}

export function onSignInRequested(listener: (returnTo?: string) => void) {
  // App owns the existing authentication screen and contribution explanation.
  signInListeners.add(listener)
  return () => signInListeners.delete(listener)
}
