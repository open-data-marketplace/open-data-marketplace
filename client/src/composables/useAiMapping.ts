import { computed, onBeforeUnmount, onMounted, ref, watch, type Ref } from 'vue'
import { ApiError } from '../services/auth'
import {
  clearMapping,
  decideMapping,
  getMapping,
  startMapping,
  type AnalysisRead,
} from '../services/aiMapping'
import { usePersistentViewState } from './usePersistentViewState'
import {
  clearCollectionMapping,
  decideCollectionMapping,
  getCollectionMapping,
  startCollectionMapping,
  type CollectionAnalysisRead,
} from '../services/collectionMapping'
import {
  clearPhysicalMapping,
  decidePhysicalMapping,
  getPhysicalMapping,
  startPhysicalMapping,
  type PhysicalAnalysisRead,
} from '../services/physicalMapping'

export function useAiMapping(
  ownerId: number,
  allowed: Ref<boolean>,
  collection = false,
  physical = false,
) {
  // A durable run ID is the only review state stored in the URL; decisions remain server-owned.
  const analysisId = ref<number | null>(null)
  usePersistentViewState(
    `${physical ? 'logical-data-models' : collection ? 'business-layer/collections' : 'glossary'}/${ownerId}/ai-mapper`,
    {
      analysis: analysisId,
    },
  )
  const analysis = ref<AnalysisRead | CollectionAnalysisRead | PhysicalAnalysisRead | null>(null)
  const submitting = ref(false)
  const clearing = ref(false)
  const restoring = ref(false)
  const error = ref('')
  const denied = ref(false)
  const updating = ref<Set<number>>(new Set())
  const decisionErrors = ref<Record<number, string>>({})
  const running = computed(
    () => !!analysis.value && ['queued', 'running'].includes(analysis.value.status),
  )
  const blocked = computed(() => !allowed.value || denied.value)
  const canClear = computed(
    () =>
      analysisId.value !== null &&
      !submitting.value &&
      !clearing.value &&
      !updating.value.size &&
      !blocked.value,
  )
  let timer: ReturnType<typeof setTimeout> | undefined
  let controller: AbortController | undefined
  let disposed = false

  function stopPolling() {
    // Leaving the tab or losing permission stops both scheduled and in-flight reads.
    clearTimeout(timer)
    controller?.abort()
  }
  function failureMessage(failure: unknown): string {
    // Preserve the backend's eligibility and permission explanation without inventing a local decision.
    if (failure instanceof ApiError && [401, 403].includes(failure.status)) denied.value = true
    return failure instanceof Error ? failure.message : 'The request failed. Please try again.'
  }
  function schedule() {
    // Sequential polling avoids overlapping requests and stops at every terminal analysis state.
    clearTimeout(timer)
    if (!disposed && running.value && !blocked.value) timer = setTimeout(() => void refresh(), 1500)
  }
  async function refresh() {
    // A failed status read pauses polling and exposes an explicit recovery action.
    if (analysisId.value === null || blocked.value || clearing.value) return
    stopPolling()
    const requestController = new AbortController()
    const runId = analysisId.value
    controller = requestController
    restoring.value = true
    error.value = ''
    try {
      const result = await (
        physical ? getPhysicalMapping : collection ? getCollectionMapping : getMapping
      )(ownerId, runId, requestController.signal)
      if (disposed || requestController.signal.aborted || analysisId.value !== runId) return
      analysis.value = result
      schedule()
    } catch (failure) {
      if (!disposed && !requestController.signal.aborted) error.value = failureMessage(failure)
    } finally {
      if (!disposed && controller === requestController) restoring.value = false
    }
  }
  async function analyze(assetId: number) {
    // Keep the previous run and its decisions intact unless a new run is successfully queued.
    if (
      submitting.value ||
      clearing.value ||
      running.value ||
      restoring.value ||
      blocked.value ||
      updating.value.size > 0
    )
      return
    submitting.value = true
    error.value = ''
    try {
      const result = physical
        ? await startPhysicalMapping(ownerId, { asset_id: assetId })
        : collection
          ? await startCollectionMapping(ownerId, { logical_model_id: assetId })
          : await startMapping(ownerId, { asset_id: assetId })
      if (disposed) return
      analysis.value = result
      analysisId.value = result.id
      decisionErrors.value = {}
      schedule()
    } catch (failure) {
      if (!disposed) error.value = failureMessage(failure)
    } finally {
      if (!disposed) submitting.value = false
    }
  }
  async function decide(suggestionId: number, decision: 'accept' | 'decline') {
    // Each proposal owns its pending state; other rows remain available during this write.
    if (
      !analysis.value ||
      updating.value.has(suggestionId) ||
      running.value ||
      blocked.value ||
      clearing.value
    )
      return
    const runId = analysis.value.id
    updating.value = new Set(updating.value).add(suggestionId)
    delete decisionErrors.value[suggestionId]
    try {
      const result = await (
        physical ? decidePhysicalMapping : collection ? decideCollectionMapping : decideMapping
      )(ownerId, runId, suggestionId, decision)
      if (disposed || analysis.value?.id !== runId) return
      const row = analysis.value.suggestions?.find((item) => item.id === result.id)
      if (row) Object.assign(row, result)
    } catch (failure) {
      if (!disposed && analysis.value?.id === runId)
        decisionErrors.value[suggestionId] = failureMessage(failure)
    } finally {
      updating.value = new Set([...updating.value].filter((id) => id !== suggestionId))
    }
  }
  async function clear(): Promise<boolean> {
    // Preserve the review and URL on failure; reset only after deletion is confirmed by the server.
    if (!canClear.value || analysisId.value === null) return false
    clearing.value = true
    error.value = ''
    stopPolling()
    restoring.value = false
    try {
      await (physical ? clearPhysicalMapping : collection ? clearCollectionMapping : clearMapping)(
        ownerId,
        analysisId.value,
      )
    } catch (failure) {
      // Another reviewer may already have removed this run; its stale bookmark can still be cleared.
      if (!(failure instanceof ApiError && failure.status === 404)) {
        if (!disposed) error.value = failureMessage(failure)
        schedule()
        return false
      }
    } finally {
      clearing.value = false
    }
    if (disposed) return false
    analysis.value = null
    analysisId.value = null
    decisionErrors.value = {}
    return true
  }
  watch(blocked, (value) => {
    if (value) stopPolling()
  })
  onMounted(() => {
    if (analysisId.value !== null) void refresh()
  })
  onBeforeUnmount(() => {
    disposed = true
    stopPolling()
  })
  return {
    analysis,
    analysisId,
    submitting,
    clearing,
    canClear,
    clear,
    restoring,
    error,
    running,
    blocked,
    updating,
    decisionErrors,
    analyze,
    refresh,
    decide,
  }
}
