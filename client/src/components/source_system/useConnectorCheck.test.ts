import { effectScope, ref } from 'vue'
import { expect, it } from 'vitest'
import { useConnectorCheck } from './useConnectorCheck'

it('keeps the active check when a superseded connector finishes', async () => {
  const scope = effectScope()
  const connector = ref('mysql')
  const check = scope.run(() => useConnectorCheck<string>(() => [connector.value], String))!
  try {
    let rejectOld!: (error: Error) => void
    let resolveReplacement!: (result: string) => void
    const first = check.run(
      () =>
        new Promise((_resolve, reject) => {
          rejectOld = reject
        }),
    )
    connector.value = 'postgresql'
    const second = check.run(
      () =>
        new Promise((resolve) => {
          resolveReplacement = resolve
        }),
    )
    rejectOld(new Error('Old connector unavailable'))
    await first
    expect(check.pending.value).toBe(true)
    expect(check.error.value).toBe('')
    expect(check.result.value).toBeNull()

    resolveReplacement('PostgreSQL 16')
    await second
    expect(check.pending.value).toBe(false)
    expect(check.result.value).toBe('PostgreSQL 16')
  } finally {
    scope.stop()
  }
})
