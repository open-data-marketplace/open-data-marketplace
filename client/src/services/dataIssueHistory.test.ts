import { afterEach, describe, expect, it, vi } from 'vitest'
import { historyDate, historyEventTitle, historyVersion } from './dataIssueHistory'

afterEach(() => vi.unstubAllEnvs())

describe('Data Issue history presentation', () => {
  it('distinguishes lifecycle stage labels from event titles', () => {
    expect(historyVersion(3, 'PLANNED')).toBe('Version 3 · Planned')
    expect(historyEventTitle('PLANNING_COMPLETED')).toBe('Remediation planned')
  })

  it('treats naive snapshot timestamps as UTC, like the issue API', () => {
    // SQLAlchemy snapshot JSON omits the UTC suffix that normal issue responses supply.
    vi.stubEnv('TZ', 'Europe/Paris')
    expect(historyDate('2026-11-24T11:00:00')).toBe(historyDate('2026-11-24T11:00:00Z'))
  })

  it('preserves explicit timezone offsets', () => {
    expect(historyDate('2026-11-24T12:00:00+01:00')).toBe(historyDate('2026-11-24T11:00:00Z'))
  })

  it('keeps an unparseable historical value readable', () => {
    expect(historyDate('Date not recorded')).toBe('Date not recorded')
  })
})
