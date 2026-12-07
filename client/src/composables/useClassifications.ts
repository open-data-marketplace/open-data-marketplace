import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import {
  classificationKey,
  getEffectiveClassifications,
  type EffectiveClassification,
  type TargetReference,
} from '../services/classifications'

export function useClassifications(targets: () => TargetReference[]) {
  // Each page owns its visible batch; old responses cannot bleed across routes or pagination.
  const items = shallowRef(new Map<string, EffectiveClassification>())
  const loading = ref(false)
  const error = ref('')
  let controller: AbortController | undefined
  let sequence = 0
  const identities = computed(() => targets().map(classificationKey).join(','))
  async function reload() {
    // Clear stale badges immediately and preserve unavailable states instead of inventing Unclassified.
    const current = ++sequence
    controller?.abort()
    controller = new AbortController()
    items.value = new Map()
    error.value = ''
    const batch = targets()
    loading.value = batch.length > 0
    if (!batch.length) return
    try {
      const rows = await getEffectiveClassifications(batch, controller.signal)
      if (current === sequence)
        items.value = new Map(rows.map((row) => [classificationKey(row), row]))
    } catch (caught) {
      if (current === sequence)
        error.value =
          caught instanceof Error ? caught.message : 'Classification could not be loaded.'
    } finally {
      if (current === sequence) loading.value = false
    }
  }
  watch(identities, reload, { immediate: true })
  onBeforeUnmount(() => {
    ++sequence
    controller?.abort()
  })
  return { items, loading, error, reload }
}
