import { onBeforeUnmount, ref, shallowRef } from 'vue'

export function useRetryableSearch<Input, Result>(
  lookup: (input: Input, signal: AbortSignal) => Promise<Result>,
  options: { timeoutMs?: number } = {},
) {
  // One owner coordinates manual recovery, delayed typing and cancellation without automatic retries.
  const result = shallowRef<Result>()
  const loading = ref(false)
  const error = ref(false)
  const hasSearched = ref(false)
  const retrying = ref(false)
  let generation = 0
  let lastInput: Input
  let hasInput = false
  let controller: AbortController | undefined
  let debounce: ReturnType<typeof setTimeout> | undefined
  let timeout: ReturnType<typeof setTimeout> | undefined

  function cancel() {
    // Invalidate before aborting so superseded requests cannot publish results or errors.
    generation++
    clearTimeout(debounce)
    clearTimeout(timeout)
    controller?.abort()
    loading.value = false
    retrying.value = false
  }
  async function execute(input: Input, current: number) {
    // A stalled request is a recoverable failure even when a legacy loader ignores its signal.
    const requestController = new AbortController()
    controller = requestController
    const timer = setTimeout(() => {
      if (current !== generation) return
      generation++
      requestController.abort()
      loading.value = false
      retrying.value = false
      error.value = true
      hasSearched.value = true
    }, options.timeoutMs ?? 15000)
    timeout = timer
    try {
      const value = await lookup(input, requestController.signal)
      if (current !== generation) return
      result.value = value
      hasSearched.value = true
    } catch {
      if (current !== generation) return
      error.value = true
      hasSearched.value = true
    } finally {
      clearTimeout(timer)
      if (current === generation) {
        loading.value = false
        retrying.value = false
      }
    }
  }
  function run(input: Input, delay = 0) {
    // Callers pass a fresh criteria snapshot, so retry preserves the failed query and its scope.
    cancel()
    lastInput = input
    hasInput = true
    result.value = undefined
    error.value = false
    hasSearched.value = false
    loading.value = true
    const current = generation
    if (delay) debounce = setTimeout(() => void execute(input, current), delay)
    else void execute(input, current)
  }
  function retry() {
    // Manual clicks coalesce while pending; failure can always be retried again without changing input.
    if (loading.value || !error.value || !hasInput) return
    run(lastInput)
    retrying.value = loading.value
  }
  function reset() {
    // A committed selection releases its previous query and any outstanding request.
    cancel()
    result.value = undefined
    error.value = false
    hasSearched.value = false
    hasInput = false
  }
  onBeforeUnmount(cancel)
  return { result, loading, error, hasSearched, retrying, run, retry, cancel, reset }
}
