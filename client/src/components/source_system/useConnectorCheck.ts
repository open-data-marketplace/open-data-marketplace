import { onScopeDispose, ref, shallowRef, watch } from 'vue'

// A check belongs to the current source, connector settings and, when applicable, test sample.
export function useConnectorCheck<Result>(
  draft: () => readonly unknown[],
  message: (error: unknown) => string,
  sample?: () => string,
) {
  const pending = ref(false)
  const result = shallowRef<Result | null>(null)
  const error = ref('')
  let generation = 0

  // Superseded requests may finish on the server, but they no longer own any editor state.
  function invalidate() {
    generation += 1
    pending.value = false
    result.value = null
    error.value = ''
  }
  watch(draft, invalidate, { deep: true, flush: 'sync' })
  if (sample) {
    // Choosing another sample invalidates an in-flight sample without discarding a settled test.
    watch(
      sample,
      () => {
        if (pending.value) invalidate()
      },
      { flush: 'sync' },
    )
  }
  onScopeDispose(invalidate)

  // Only the active check can publish an outcome or clear the current progress indicator.
  async function run(check: () => Promise<Result>, accept?: (value: Result) => void) {
    if (pending.value) return
    const current = ++generation
    pending.value = true
    result.value = null
    error.value = ''
    try {
      const value = await check()
      if (current !== generation) return
      pending.value = false
      // Some results choose a warehouse and thereby update the draft being tested.
      accept?.(value)
      result.value = value
    } catch (caught) {
      if (current === generation) {
        pending.value = false
        error.value = message(caught)
      }
    }
  }

  return { pending, result, error, run }
}
