import { expect, it } from 'vitest'
import { sourceConnectionEndpoint } from './sourceConnectionEndpoint'

it.each([
  ['create', ' Warehouse_1 ', true],
  ['edit', 'a'.repeat(32), true],
  ['edit', 'a'.repeat(33), false],
  ['create', '_warehouse', false],
  ['edit', 'warehouse/path', false],
] as const)('checks the %s DSN %s independently of credentials', (_, host, valid) => {
  // Stored network settings must never override an operator-configured DSN.
  const result = sourceConnectionEndpoint(true, { host, port: 3306, database_name: 'previous' })
  expect(!result.error).toBe(valid)
  expect(result.payload).toEqual({ host: host.trim(), port: 1, database_name: null })
})

it('keeps network settings for direct database connections', () => {
  // Network connectors retain their configured port and trimmed database.
  expect(
    sourceConnectionEndpoint(false, { host: ' localhost ', port: 3306, database_name: ' sales ' }),
  ).toEqual({ error: '', payload: { host: 'localhost', port: 3306, database_name: 'sales' } })
})
