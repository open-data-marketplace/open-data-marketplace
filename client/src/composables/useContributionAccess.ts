import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  getEffectiveCapabilities,
  type AuthorizationResource,
  type CapabilityContext,
} from '../services/authorization'
import type { EffectiveCapabilities } from '../services/generated/effective_capabilities'

type Action =
  | 'contribute'
  | 'create'
  | 'edit'
  | 'publish'
  | 'manage_relationships'
  | 'manage_logical_mappings'
  | 'manage_classification'

export function useContributionAccess(
  resource: AuthorizationResource | (() => AuthorizationResource),
  context: () => CapabilityContext,
  action: Action | (() => Action) = () => (context().resourceId ? 'edit' : 'create'),
  enabled: () => boolean = () => true,
) {
  // Permission refreshes have their own lifetime and never reload or replace the author's draft.
  const capabilities = ref<EffectiveCapabilities | null>(null)
  const loading = ref(true)
  const error = ref('')
  let generation = 0
  let alive = true
  let timer: ReturnType<typeof setInterval> | undefined
  const key = computed(() =>
    JSON.stringify([typeof resource === 'function' ? resource() : resource, context(), enabled()]),
  )
  function permits(result: EffectiveCapabilities | null) {
    // Availability-only checks supplement custom action rights; they never replace those rights.
    const operation = typeof action === 'function' ? action() : action
    return operation === 'contribute'
      ? !!result && !result.contribution_restriction
      : result?.[operation] === true
  }
  const allowed = computed(() => permits(capabilities.value))
  const message = computed(() =>
    !enabled()
      ? ''
      : error.value ||
        (!loading.value && !allowed.value
          ? capabilities.value?.contribution_restriction?.message ||
            'Contributions are unavailable for this destination. Your entered values are kept. Choose an eligible domain or ask an administrator.'
          : ''),
  )
  async function check() {
    // Recheck immediately before submitting, including after a Settings change in another session.
    if (!enabled()) return false
    const current = ++generation
    const requestedKey = key.value
    error.value = ''
    try {
      const result = await getEffectiveCapabilities(
        typeof resource === 'function' ? resource() : resource,
        context(),
      )
      if (!alive || current !== generation || requestedKey !== key.value) return false
      capabilities.value = result
      return permits(result)
    } catch {
      if (alive && current === generation) {
        capabilities.value = null
        error.value =
          'Contribution permissions could not be checked. Your entered values are kept. Try again before submitting.'
      }
      return false
    } finally {
      if (alive && current === generation) loading.value = false
    }
  }
  const refresh = () => {
    void check()
  }
  watch(
    key,
    () => {
      // A newly selected destination cannot reuse the prior destination's permission while loading.
      capabilities.value = null
      loading.value = true
      if (enabled()) refresh()
      else loading.value = false
    },
    { immediate: true },
  )
  onMounted(() => {
    window.addEventListener('focus', refresh)
    window.addEventListener('contributions-changed', refresh)
    window.addEventListener('storage', refresh)
    timer = setInterval(refresh, 30_000)
  })
  onBeforeUnmount(() => {
    alive = false
    generation++
    clearInterval(timer)
    window.removeEventListener('focus', refresh)
    window.removeEventListener('contributions-changed', refresh)
    window.removeEventListener('storage', refresh)
  })
  return { allowed, message, loading, capabilities, check }
}
