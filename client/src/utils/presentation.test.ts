import { expect, it } from 'vitest'
import { formatDate, userName } from './presentation'
import { parseUtcTimestamp } from './relativeDateTime'

it('keeps a calendar day local and converts instants at midnight to the viewer day', () => {
  // Run in both western and eastern zones to distinguish local midnight from UTC midnight.
  const local = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' })
  expect(formatDate('2026-01-01')).toBe(local.format(new Date(2026, 0, 1)))
  for (const input of [
    '2026-01-01T00:15:00',
    '2026-01-01T00:15:00Z',
    '2025-12-31T19:15:00-05:00',
  ]) {
    expect(formatDate(input)).toBe(local.format(Date.UTC(2026, 0, 1, 0, 15)))
    expect(parseUtcTimestamp(input).toISOString()).toBe('2026-01-01T00:15:00.000Z')
  }
})

it('uses available profile names before falling back to the login', () => {
  // Preserve the full identity for review tables, including long names.
  const user = { firstname: '', lastname: '', username: 'reviewer' }
  expect(userName(user)).toBe('reviewer')
  expect(userName({ ...user, lastname: 'Reviewer' })).toBe('Reviewer')
  expect(userName({ ...user, firstname: 'Alexandra', lastname: 'Van der Westhuizen' })).toBe(
    'Alexandra Van der Westhuizen',
  )
})
