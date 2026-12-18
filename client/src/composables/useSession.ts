import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  ApiError,
  getOptionalSession,
  logout,
  onAuthenticationRequired,
  pauseSessionRequests,
  type User,
} from '../services/auth'
import {
  getPublicConfiguration,
  publicDetailEndpoint,
  safeReturnRoute,
} from '../services/applicationAccess'
import type { PublicConfiguration } from '../services/generated/public_configuration'
import { setAnonymousVisitor } from '../services/accessState'
import { historyPosition, replaceSessionDestination } from './usePageHistory'
import { setViewAccount } from './usePersistentViewState'
import { setFavoritesAccount } from '../services/dataProductActions'
import { setApplicationExperiences } from '../services/experienceState'
import { refreshBranding } from '../services/branding'
import { setNavigationLocked } from './useUnsavedChanges'
import { resolveActionDecision } from './useActionConfirmation'

// A full check owns the session until it finishes. Background refreshes may only supersede each other.
type Phase = 'starting' | 'ready' | 'unavailable' | 'retrying' | 'logging-out' | 'leaving'
const refreshEvents = ['focus', 'contributions-changed', 'storage']
const destinationKey = 'marketplace.auth.returnTo'

async function publicDetailAvailable(endpoint: string) {
  // Logout has succeeded. Give the public catalogue a short opportunity to retain this page.
  const controller = new AbortController()
  let deadline: number | undefined
  try {
    const probe = fetch(`/api${endpoint}`, {
      credentials: 'same-origin',
      cache: 'no-store',
      signal: controller.signal,
    })
    // Release the shell even if a transport ignores cancellation or replies late.
    const timeout = new Promise<null>((resolve) => {
      deadline = window.setTimeout(() => {
        resolve(null)
        controller.abort()
      }, 5000)
    })
    return (await Promise.race([probe, timeout]))?.ok ?? false
  } catch {
    // An unavailable or private record returns the signed-out visitor to Discover.
    return false
  } finally {
    window.clearTimeout(deadline)
  }
}

export function useSession() {
  // A normal root visit may still have an abandoned SSO link if storage was temporarily blocked.
  const ssoReturn =
    window.location.pathname === '/' && window.location.search === '?auth_success=sso'
  if (ssoReturn) window.history.replaceState(window.history.state, '', '/' + window.location.hash)

  const phase = ref<Phase>('starting')
  const loading = computed(() => phase.value === 'starting' || phase.value === 'leaving')
  const loggingOut = computed(() => phase.value === 'logging-out' || phase.value === 'leaving')
  const checkingSession = computed(() => phase.value === 'retrying')
  const sessionUnavailable = computed(() => phase.value === 'unavailable' || checkingSession.value)
  const logoutError = ref('')
  const expired = ref(false)
  const user = ref<User | null>(null)
  const authenticationRequired = computed(() => expired.value && !!user.value)
  const sessionRejected = computed(() => expired.value && !user.value)
  let accessCheck: AbortController | undefined
  let timer: ReturnType<typeof setInterval> | undefined
  watch(
    () => user.value?.id ?? null,
    (id) => {
      // Both remembered destinations and favourites follow the active account.
      setViewAccount(id)
      setFavoritesAccount(id)
    },
    { immediate: true, flush: 'sync' },
  )
  const configuration = ref<PublicConfiguration | null>(null)
  watch(configuration, (value) => setApplicationExperiences(value?.experiences), { flush: 'sync' })
  const publicMode = computed(() => configuration.value?.access_mode === 'public')
  const registrationEnabled = computed(() => configuration.value?.registration_enabled === true)
  const canBrowse = computed(
    () => Boolean(user.value) || (publicMode.value && !sessionRejected.value),
  )
  // Block navigation before the browser can open another native modal over recovery.
  watch(
    () => sessionUnavailable.value || authenticationRequired.value,
    (locked) => {
      setNavigationLocked(locked)
      if (locked) resolveActionDecision(false)
    },
    { flush: 'sync' },
  )

  // Local sign-in follows the current address unless the visitor requested a contribution.
  let contribution: string | undefined
  function rememberDestination(requested?: string) {
    contribution = safeReturnRoute(requested)
  }
  function clearDestination() {
    // Successful session changes never depend on storage permission.
    contribution = undefined
    try {
      sessionStorage.removeItem(destinationKey)
    } catch {
      // Storage is optional for local sign-in.
    }
  }
  function saveSsoDestination() {
    // Only a provider redirect needs to carry the destination across documents.
    const route = contribution ?? safeReturnRoute(window.location.hash)
    try {
      sessionStorage.removeItem(destinationKey)
      if (route) sessionStorage.setItem(destinationKey, route)
    } catch {
      // A blocked write must not prevent the provider redirect.
    }
  }
  function readSsoDestination() {
    // The provider returns to the bare site root. Explicit links always retain their own address.
    if (window.location.pathname !== '/' || window.location.hash || window.location.search)
      return undefined
    try {
      return safeReturnRoute(sessionStorage.getItem(destinationKey))
    } catch {
      return undefined
    }
  }
  function restoreDestination(account: User, useStartPage = true) {
    const route = contribution ?? safeReturnRoute(window.location.hash)
    clearDestination()
    // Explicit links and return destinations take precedence over a personal start page.
    if (route) {
      // Preserve entry ownership until a returning or replacement account is confirmed.
      if (window.location.hash === '#' + route)
        window.history.replaceState(window.history.state, '', `/#${route}`)
      else replaceSessionDestination(`/#${route}`)
    } else if (
      useStartPage &&
      window.location.pathname === '/' &&
      !window.location.hash &&
      account.start_domain_id
    )
      replaceSessionDestination(`/#domains/${account.start_domain_id}`)
  }

  function expireSession() {
    // A protected request can require reauthentication while an editor is mounted.
    if (!user.value || expired.value) return
    expired.value = true
  }
  const stopAuthenticationListener = onAuthenticationRequired(expireSession)

  function lockSession() {
    // Keep the mounted editor and stop protected requests until identity is known again.
    pauseSessionRequests(true)
    phase.value = 'unavailable'
  }

  function reconcile(account: User | null) {
    // Losing the session while editing requires sign-in. A different account remounts the keyed shell.
    if (user.value && !account) return expireSession()
    const entering = !user.value
    user.value = account
    expired.value = false
    setAnonymousVisitor(!account && publicMode.value)
    if (account && entering) restoreDestination(account)
  }

  async function verify(background = false) {
    // Ignore focus and timer events while a foreground transition owns the session.
    if (background) {
      if (phase.value !== 'ready') return
      void refreshBranding()
    } else if (phase.value === 'unavailable') phase.value = 'retrying'
    else if (phase.value !== 'starting' || accessCheck) return
    accessCheck?.abort()
    const check = new AbortController()
    accessCheck = check
    const deadline = window.setTimeout(() => {
      check.abort()
      lockSession()
    }, 15000)
    const clearDeadline = () => window.clearTimeout(deadline)
    check.signal.addEventListener('abort', clearDeadline, { once: true })
    let config: PublicConfiguration | undefined
    try {
      config = await getPublicConfiguration(check.signal)
      if (check.signal.aborted) return
      if (background) {
        // Configuration refreshes alone cannot replace a signed-in account.
        configuration.value = config
        setAnonymousVisitor(!user.value && !expired.value && publicMode.value)
        return
      }
      const account = await getOptionalSession(check.signal)
      if (check.signal.aborted) return
      // The redirect is a navigation hint. Only the server can confirm the session.
      if (ssoReturn && !configuration.value && account) contribution = readSsoDestination()
      configuration.value = config
      reconcile(account)
    } catch (caught) {
      if (check.signal.aborted) return
      if (!config || !(caught instanceof ApiError) || caught.status !== 401) {
        lockSession()
        return
      }
      // A rejected cookie never permits silent anonymous browsing.
      configuration.value = config
      expired.value = true
      setAnonymousVisitor(false)
    } finally {
      clearDeadline()
      if (accessCheck === check) accessCheck = undefined
    }
    pauseSessionRequests(authenticationRequired.value)
    // Reconcile the account-keyed shell before releasing the recovery dialog.
    await nextTick()
    phase.value = 'ready'
  }

  function refresh() {
    void verify(true)
  }
  onMounted(() => {
    void verify()
    timer = setInterval(refresh, 60000)
    for (const event of refreshEvents) window.addEventListener(event, refresh)
  })
  onBeforeUnmount(() => {
    accessCheck?.abort()
    pauseSessionRequests(false)
    setNavigationLocked(false)
    stopAuthenticationListener()
    clearInterval(timer)
    for (const event of refreshEvents) window.removeEventListener(event, refresh)
  })
  async function handleLogout() {
    // Do not clear a visible session until its server-side revocation succeeds.
    if (loggingOut.value) return
    accessCheck?.abort()
    phase.value = 'logging-out'
    logoutError.value = ''
    const clearingExpiredSession = sessionRejected.value
    try {
      await logout()
      phase.value = 'leaving'
      clearDestination()
      setAnonymousVisitor(publicMode.value)
      user.value = null
      expired.value = false
      if (publicMode.value && clearingExpiredSession) {
        replaceSessionDestination('/#discover')
        return
      }
      const route = safeReturnRoute(window.location.hash) ?? 'discover'
      const endpoint = publicDetailEndpoint(route)
      if (publicMode.value && endpoint) {
        // Back or Forward can move the visitor while we check the original detail page.
        const position = historyPosition()
        const url = window.location.href
        const available = await publicDetailAvailable(endpoint)
        if (!available && historyPosition() === position && window.location.href === url) {
          replaceSessionDestination('/#discover')
        }
      } else if (
        publicMode.value &&
        /^(?:admin|users|requests|my-tasks|my-issues|saved|activity|data-use-contracts|ask-the-agent|data-management-maturity)/.test(
          route,
        )
      ) {
        replaceSessionDestination('/#discover')
      }
    } catch {
      logoutError.value = sessionRejected.value
        ? 'Your expired session could not be cleared. Please retry.'
        : 'Logout could not be confirmed. Please retry before leaving this device.'
    } finally {
      phase.value = 'ready'
    }
  }

  function authenticate(account: User) {
    // Resume only the same person's work. Never replay a mutation after reauthentication.
    accessCheck?.abort()
    // A login submitted before an outage can finish during Retry. Verify its cookie before entering.
    if (sessionUnavailable.value) {
      lockSession()
      return false
    }
    const resuming = authenticationRequired.value && user.value?.id === account.id
    restoreDestination(account, !resuming)
    user.value = account
    expired.value = false
    pauseSessionRequests(false)
    setAnonymousVisitor(false)
    logoutError.value = ''
    return resuming
  }
  function handleUpdatedUser(updated: User) {
    // Self-suspension leaves no anonymous fallback for a rejected authenticated account.
    if (user.value?.id === updated.id) {
      user.value = updated.is_disabled
        ? null
        : { start_domain_id: user.value.start_domain_id, ...updated }
      if (updated.is_disabled) expired.value = true
    }
  }

  return {
    user,
    configuration,
    loading,
    checkingSession,
    sessionUnavailable,
    sessionRejected,
    authenticationRequired,
    publicMode,
    registrationEnabled,
    canBrowse,
    loggingOut,
    logoutError,
    checkSession: () => verify(),
    authenticate,
    handleUpdatedUser,
    handleLogout,
    rememberDestination,
    saveSsoDestination,
    clearDestination,
  }
}
