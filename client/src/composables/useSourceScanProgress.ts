import { onBeforeUnmount, ref, type Ref } from 'vue'
import {
  cancelSourceScan,
  streamSourceScanProgress,
  queueSourceScan,
} from '../services/sourceScanProgress'
import type { ScanProgressRead } from '../services/generated/scan_progress_read'
import type { SourceSystemSyncRunRead } from '../services/generated/source_system_sync_run_read'

export function useSourceScanProgress(
  systemId: () => number,
  run: Ref<SourceSystemSyncRunRead | null>,
  onTerminal: (status: SourceSystemSyncRunRead['status']) => Promise<void>,
) {
  // The run, rather than the dialog lifetime, owns observation and duplicate prevention.
  const open = ref(false)
  const submitting = ref(false)
  const progress = ref<ScanProgressRead | null>(null)
  const connectionError = ref('')
  const startError = ref('')
  let controller: AbortController | undefined
  let tracked: number | undefined
  let disposed = false
  let generation = 0
  // Retain a key after transport failure so a retry resolves the original durable request.
  let pendingRequestKey: string | undefined

  const cancelling = ref(false)
  async function cancel() {
    // Keep the same run and stream so reload/revisit observes the durable cancellation outcome.
    if (!run.value || cancelling.value) return
    cancelling.value = true
    const requestGeneration = generation
    const id = run.value.id
    try {
      const current = await cancelSourceScan(systemId(), id)
      if (disposed || generation !== requestGeneration || run.value?.id !== id) return
      progress.value = current
      run.value = { ...run.value, status: progress.value.status }
      await onTerminal(progress.value.status)
    } catch {
      if (!disposed && generation === requestGeneration)
        connectionError.value = 'Scan cancellation failed. Reconnect to check its current state.'
    } finally {
      cancelling.value = false
    }
  }
  function stop() {
    // This releases browser resources without changing the worker's job or lease.
    controller?.abort()
    controller = undefined
    tracked = undefined
  }
  function reset() {
    // Navigation forgets observation locally; an already submitted job remains durable on its source.
    generation += 1
    stop()
    run.value = null
    progress.value = null
    open.value = false
    submitting.value = false
    connectionError.value = ''
    startError.value = ''
    pendingRequestKey = undefined
  }
  function monitor(id: number) {
    // Reopening a healthy stream follows the same run without another request to start.
    if (tracked === id && controller && !controller.signal.aborted) return
    stop()
    if (progress.value?.run_id !== id) progress.value = null
    tracked = id
    const active = new AbortController()
    controller = active
    connectionError.value = ''
    void streamSourceScanProgress(
      systemId(),
      id,
      (current) => {
        if (disposed || active.signal.aborted) return
        if (
          progress.value?.run_id === id &&
          (current.sequence ?? 0) < (progress.value.sequence ?? 0)
        )
          return
        progress.value = current
        if (run.value?.id === id) {
          run.value = {
            ...run.value,
            status: current.status,
            job_kind: current.job_kind,
            quality_metrics_json: current.quality_metrics_json,
            assets_discovered: current.assets_discovered,
            assets_created: current.assets_created,
            assets_updated: current.assets_updated,
            assets_unchanged: current.assets_unchanged,
            relationships_created: current.relationships_created,
            assets_marked_missing: current.assets_marked_missing,
            error_code: current.error_code,
            error_message: current.error_message,
          }
        }
        if (!['queued', 'running'].includes(current.status)) {
          stop()
          void onTerminal(current.status)
        }
      },
      active.signal,
    ).catch(() => {
      if (!disposed && !active.signal.aborted) {
        stop()
        connectionError.value =
          'Progress connection lost. The scan may still be running. Reconnect to check its current state.'
      }
    })
  }
  async function start(queueAnother = false) {
    // The synchronous guard closes the double-click gap before the accepted run arrives.
    open.value = true
    if (
      submitting.value ||
      (!queueAnother && run.value && ['queued', 'running'].includes(run.value.status))
    )
      return
    const attempt = generation
    const sourceId = systemId()
    submitting.value = true
    startError.value = ''
    progress.value = null
    try {
      pendingRequestKey ??= crypto.randomUUID()
      const accepted = await queueSourceScan(sourceId, { 'Idempotency-Key': pendingRequestKey })
      pendingRequestKey = undefined
      if (disposed || generation !== attempt || sourceId !== systemId()) return
      run.value = accepted
      monitor(accepted.id)
    } catch {
      if (disposed || generation !== attempt || sourceId !== systemId()) return
      // A rejected request must not be represented as another caller's accepted execution.
      if (!disposed)
        startError.value =
          'Unable to queue a scan. Check the connection and retry; the same request key prevents duplicate jobs.'
    } finally {
      if (!disposed && generation === attempt) submitting.value = false
    }
  }
  function reconnect() {
    // Resuming observation never changes scan scope, policy or queue state.
    if (run.value) monitor(run.value.id)
  }
  onBeforeUnmount(() => {
    disposed = true
    stop()
  })
  return {
    cancel,
    cancelling,
    open,
    submitting,
    progress,
    connectionError,
    startError,
    monitor,
    stop,
    start,
    reconnect,
    reset,
  }
}
