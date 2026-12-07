import { ref, watch } from 'vue'
import { getAssetQualityAggregate, type DataQualityAssetAggregate } from '../services/dataQuality'

export function useAssetQualityAggregate(assetId: () => number | null) {
  // The Overview and quality tab share one effective assessment for the selected Asset.
  const assessment = ref<DataQualityAssetAggregate | null>(null)
  const loading = ref(false)
  const error = ref('')
  let requestNumber = 0
  async function load(offset = assessment.value?.offset ?? 0) {
    const id = assetId()
    if (id === null) return
    const request = ++requestNumber
    loading.value = true
    error.value = ''
    try {
      const result = await getAssetQualityAggregate(id, offset)
      if (request === requestNumber && id === assetId()) assessment.value = result
    } catch {
      if (request === requestNumber && id === assetId())
        error.value = 'Effective quality could not be loaded. Please try again.'
    } finally {
      if (request === requestNumber && id === assetId()) loading.value = false
    }
  }
  watch(
    assetId,
    () => {
      ++requestNumber
      assessment.value = null
      error.value = ''
      loading.value = false
      void load(0)
    },
    { immediate: true },
  )
  return { assessment, loading, error, load }
}
