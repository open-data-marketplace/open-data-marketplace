import type { Metric } from '../../services/generated/metric'
import type { CoverageMetric } from '../../services/generated/coverage_metric'

export type StatusMetric = Pick<
  Metric,
  'numerator' | 'denominator' | 'percentage' | 'percentage_status'
> & {
  kpi_key?: string
  key?: string
}

type Policy =
  | { direction: 'lower'; good: number; watch: number }
  | { direction: 'higher'; good: number; watch: number }
const gap: Policy = { direction: 'lower', good: 5, watch: 20 }
// Attention thresholds are presentation policy, not measurement definitions or an overall score.
export const maturityStatusPolicies: Readonly<
  Record<
    Metric['kpi_key'] | CoverageMetric['key'] | 'domain_product_reuse' | 'domain_cde_coverage',
    Policy
  >
> = {
  use_cases_without_meaningful_business_value: { ...gap },
  data_products_without_consuming_use_cases: { ...gap },
  data_assets_without_description: { ...gap },
  data_assets_without_effective_data_owner: { ...gap },
  data_products_without_business_terms: { ...gap },
  domain_product_reuse: { direction: 'higher', good: 90, watch: 70 },
  domain_cde_coverage: { direction: 'higher', good: 100 - gap.good, watch: 100 - gap.watch },
  approved_cdes: { direction: 'higher', good: 90, watch: 70 },
  approved_cdes_with_data_quality_coverage_gaps: { ...gap },
  data_products_with_data_quality_coverage_gaps: { ...gap },
  source_systems_with_data_quality_coverage_gaps: { ...gap },
  data_assets_without_active_checks: { ...gap },
}
export type MaturityStatus = 'good' | 'watch' | 'attention' | 'not-applicable' | 'unavailable'
export const maturityStatusLabels: Record<MaturityStatus, string> = {
  good: 'Good',
  watch: 'Watch',
  attention: 'Needs attention',
  'not-applicable': 'Not applicable',
  unavailable: 'Unavailable',
}
function policyFor(key: string) {
  return Object.entries(maturityStatusPolicies).find(([name]) => name === key)?.[1]
}
export function resolveMaturityStatus(
  metric: StatusMetric | null | undefined,
  key = metric?.kpi_key ?? metric?.key ?? '',
): MaturityStatus {
  const policy = policyFor(key)
  if (
    !metric ||
    !policy ||
    (metric.kpi_key ?? metric.key) !== key ||
    !Number.isSafeInteger(metric.numerator) ||
    !Number.isSafeInteger(metric.denominator) ||
    metric.numerator < 0 ||
    metric.denominator < 0 ||
    metric.numerator > metric.denominator
  )
    return 'unavailable'
  if (metric.denominator === 0) return 'not-applicable'
  if (metric.percentage_status === 'not_applicable') return 'not-applicable'
  const value = metric.percentage
  if (
    metric.percentage_status !== 'available' ||
    value === null ||
    !Number.isFinite(value) ||
    value < 0 ||
    value > 100
  )
    return 'unavailable'
  // Compare unrounded counts so display precision cannot move a record across a threshold.
  const exactPercentage = (100 * metric.numerator) / metric.denominator
  if (policy.direction === 'lower')
    return exactPercentage <= policy.good
      ? 'good'
      : exactPercentage <= policy.watch
        ? 'watch'
        : 'attention'
  return exactPercentage >= policy.good
    ? 'good'
    : exactPercentage >= policy.watch
      ? 'watch'
      : 'attention'
}
export function maturityThresholdHelp(key: string): string {
  const policy = policyFor(key)
  if (!policy) return 'No attention policy configured.'
  return policy.direction === 'lower'
    ? `Good: ≤ ${policy.good}%. Watch: > ${policy.good}% and ≤ ${policy.watch}%. Needs attention: > ${policy.watch}%.`
    : `Good: ≥ ${policy.good}%. Watch: ≥ ${policy.watch}% and < ${policy.good}%. Needs attention: < ${policy.watch}%.`
}
export function maturityPercentage(metric: StatusMetric | null | undefined): string {
  const status = resolveMaturityStatus(metric)
  if (status === 'not-applicable') return 'Not applicable — no eligible entities'
  if (status === 'unavailable') return 'Unavailable'
  // Use exactly the API precision, without a second rounding or independent ratio calculation.
  return `${metric!.percentage}%`
}
export function maturityMetricHelp(
  metric: StatusMetric | null | undefined,
  key: string,
  label: string,
): string {
  const status = resolveMaturityStatus(metric, key)
  return `${label}: ${maturityStatusLabels[status]}. ${metric ? `${metric.numerator} of ${metric.denominator} eligible records. ` : ''}${maturityPercentage(metric)}${metric?.denominator === 0 ? ': the eligible population is empty' : ''}. ${maturityThresholdHelp(key)}`
}
