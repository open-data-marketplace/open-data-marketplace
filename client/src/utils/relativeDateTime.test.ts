import { describe, expect, it } from 'vitest'
import { formatExactDateTime, formatRelativeDateTime } from './relativeDateTime'

describe('relative login dates', () => {
  const now = Date.parse('2026-10-28T12:00:00Z')

  it('formats recent sign-ins as readable relative times', () => {
    expect(formatRelativeDateTime('2026-10-28T11:48:00Z', now)).toBe('12 minutes ago')
    expect(formatRelativeDateTime('2026-10-25T12:00:00Z', now)).toBe('3 days ago')
  })

  it('uses clear fallbacks for missing or invalid timestamps', () => {
    expect(formatRelativeDateTime(null, now)).toBe('Never')
    expect(formatRelativeDateTime('not-a-date', now)).toBe('Unknown')
    expect(formatExactDateTime(undefined)).toBe('Never')
  })

  it('parses timestamps without offsets as UTC and formats an exact local value', () => {
    expect(formatExactDateTime('2026-10-28T12:00:00')).toBe(
      new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(
        new Date('2026-10-28T12:00:00Z'),
      ),
    )
  })
})
