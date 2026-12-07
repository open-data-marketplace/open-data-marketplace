import { describe, expect, it } from 'vitest'
import type { Metric } from '../../services/generated/metric'
import {
  maturityPercentage,
  maturityStatusPolicies,
  maturityThresholdHelp,
  resolveMaturityStatus,
} from './maturityStatus'
export function metric(percentage: number | null, approval = false): Metric {
  return {
    kpi_key: approval ? 'approved_cdes' : 'data_assets_without_description',
    numerator: percentage === null ? 0 : Math.round(percentage * 100),
    denominator: 10_000,
    percentage,
    percentage_status: 'available',
    definition_version: '1.0.0',
  }
}
describe('maturity attention policy', () => {
  it.each([
    [0, 'good'],
    [5, 'good'],
    [5.01, 'watch'],
    [20, 'watch'],
    [20.01, 'attention'],
  ] as const)('classifies gap percentage %s as %s', (value, status) =>
    expect(resolveMaturityStatus(metric(value))).toBe(status),
  )
  it.each([
    [69.99, 'attention'],
    [70, 'watch'],
    [89.99, 'watch'],
    [90, 'good'],
    [100, 'good'],
  ] as const)('classifies approval percentage %s as %s', (value, status) =>
    expect(resolveMaturityStatus(metric(value, true))).toBe(status),
  )
  it('applies the configured direction to every independently configured policy', () => {
    for (const [key, policy] of Object.entries(maturityStatusPolicies)) {
      expect(resolveMaturityStatus({ ...metric(5), kpi_key: key })).toBe(
        policy.direction === 'higher' ? 'attention' : 'good',
      )
    }
    expect(maturityThresholdHelp('approved_cdes')).toContain('90%')
    expect(maturityThresholdHelp('unknown')).toContain('No attention policy')
  })
  it('distinguishes empty populations, missing percentages and explicitly not-applicable results', () => {
    expect(resolveMaturityStatus({ ...metric(null), denominator: 0 })).toBe('not-applicable')
    expect(resolveMaturityStatus(metric(null))).toBe('unavailable')
    expect(resolveMaturityStatus({ ...metric(5), percentage_status: 'not_applicable' })).toBe(
      'not-applicable',
    )
    expect(resolveMaturityStatus({ ...metric(0), numerator: 0 })).toBe('good')
  })
  it('never classifies invalid, missing, or unknown-policy metrics as good', () => {
    for (const value of [
      undefined,
      null,
      metric(NaN),
      metric(Infinity),
      metric(-1),
      metric(101),
      { ...metric(0), numerator: -1 },
      { ...metric(0), denominator: -1 },
      { ...metric(0), numerator: 11_000 },
      { ...metric(0), denominator: 1.5 },
    ]) {
      expect(resolveMaturityStatus(value)).toBe('unavailable')
    }
    expect(resolveMaturityStatus(metric(0), 'unknown')).toBe('unavailable')
  })
  it('preserves returned precision so displayed percentages agree with status', () => {
    expect(maturityPercentage(metric(5.01))).toBe('5.01%')
    expect(resolveMaturityStatus(metric(5.01))).toBe('watch')
    expect(maturityPercentage(metric(null))).toBe('Unavailable')
  })
})
