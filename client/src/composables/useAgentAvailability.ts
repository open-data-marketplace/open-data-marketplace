import { anonymousVisitor } from '../services/accessState'
import { inject, onMounted, provide, readonly, ref, type InjectionKey, type Ref } from 'vue'
import { getAgentReadiness } from '../services/agentReadiness'

export const agentAvailabilityKey: InjectionKey<Readonly<Ref<boolean>>> =
  Symbol('agentAvailability')

export function provideAgentAvailability() {
  // Keep assistance hidden until the server confirms that generation is configured.
  const available = ref(false)
  provide(agentAvailabilityKey, readonly(available))
  onMounted(async () => {
    if (anonymousVisitor.value) return
    try {
      const readiness = await getAgentReadiness()
      available.value = readiness.ready === true
    } catch {
      // Catalogue browsing and manual editing remain available if readiness cannot be checked.
      available.value = false
    }
  })
  return readonly(available)
}

export function useAgentAvailability() {
  // Descendant forms share the signed-in shell's readiness without extra provider requests.
  return inject(agentAvailabilityKey, readonly(ref(false)))
}
