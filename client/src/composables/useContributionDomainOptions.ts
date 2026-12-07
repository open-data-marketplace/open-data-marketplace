import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  getEffectiveCapabilitiesForDomains,
  type AuthorizationResource,
} from '../services/authorization'
import type { AppSelectOption } from '../components/shared/AppSelect.vue'

export function useContributionDomainOptions(
  resource: AuthorizationResource,
  options: () => AppSelectOption<string>[],
  selected: () => string,
) {
  // Destination choices have a separate lifetime from the authored Issue classification or remediation plan.
  const available = ref(new Set<number>())
  let generation = 0
  let active = true
  let timer: ReturnType<typeof setInterval> | undefined
  const identities = computed(() => JSON.stringify(options().map((option) => Number(option.value))))
  async function refresh() {
    // Missing or failed permission responses never offer an unchecked contribution destination.
    const current = ++generation
    try {
      const result = await getEffectiveCapabilitiesForDomains(
        resource,
        options().map((option) => Number(option.value)),
      )
      if (active && current === generation)
        available.value = new Set(
          result.items.filter((item) => item.capabilities.create).map((item) => item.resource_id),
        )
    } catch {
      if (active && current === generation) available.value = new Set()
    }
  }
  const refreshChoices = () => {
    void refresh()
  }
  watch(identities, refreshChoices, { immediate: true })
  onMounted(() => {
    window.addEventListener('focus', refreshChoices)
    window.addEventListener('contributions-changed', refreshChoices)
    window.addEventListener('storage', refreshChoices)
    timer = setInterval(refreshChoices, 30_000)
  })
  onBeforeUnmount(() => {
    active = false
    generation++
    clearInterval(timer)
    window.removeEventListener('focus', refreshChoices)
    window.removeEventListener('contributions-changed', refreshChoices)
    window.removeEventListener('storage', refreshChoices)
  })
  return computed(() =>
    options()
      .filter((option) => available.value.has(Number(option.value)) || option.value === selected())
      // Retain a disabled label for the selected domain so a restriction never appears to erase the draft's scope.
      .map((option) => ({ ...option, disabled: !available.value.has(Number(option.value)) })),
  )
}
