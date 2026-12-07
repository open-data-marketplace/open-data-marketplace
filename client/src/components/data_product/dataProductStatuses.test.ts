import { describe, expect, it } from 'vitest'
import { availableDataProductStatuses } from './dataProductStatuses'

// Controls reflect the supported lifecycle while the backend remains authoritative.
describe('Data Product lifecycle choices', () => {
  it.each(['ideation', 'design', 'build'] as const)('preserves working states for %s', (status) => {
    expect(availableDataProductStatuses(status).map((option) => option.value)).toEqual([
      'ideation',
      'design',
      'build',
      'published',
      'contained',
      'retired',
    ])
  })

  it.each([
    ['published', ['published', 'contained', 'retired']],
    ['contained', ['contained', 'retired']],
    ['retired', ['retired']],
  ] as const)('offers only supported forward actions for %s', (status, expected) => {
    expect(availableDataProductStatuses(status, true).map((option) => option.value)).toEqual(
      expected,
    )
  })

  it('retains publication restrictions even when a stale label says Build', () => {
    expect(availableDataProductStatuses('build', true).map((option) => option.value)).toEqual([
      'published',
      'contained',
      'retired',
    ])
  })
})
