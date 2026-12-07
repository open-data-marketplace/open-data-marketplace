import type { BusinessValueSummary } from '../../services/generated/business_value_summary'
import { formatBenefitEstimate } from './businessValuePresentation'

export const exposureLabels = {
  at_risk: 'DQ risk',
  attention: 'DQ attention',
  healthy: 'DQ healthy',
  not_monitored: 'Not monitored',
  no_data_products: 'No Data Products',
}
export const exposureTones = {
  at_risk: 'danger',
  attention: 'warning',
  healthy: 'success',
  not_monitored: 'neutral',
  no_data_products: 'neutral',
} as const
export function businessValueText(value: BusinessValueSummary): string {
  // Format the selected stored benefit only; no summing, conversion or annualization happens in Vue.
  if (value.type === 'unregistered') return 'Business value not registered'
  if (value.type === 'qualitative') return value.name ?? 'Qualitative benefit'
  return formatBenefitEstimate({
    value_type: 'QUANTITATIVE',
    estimated_value: value.amount,
    unit: value.unit,
    frequency: value.frequency ?? 'ONE_OFF',
    recurrence_period: value.recurrence_period,
  })
}
export function businessValueContext(value: BusinessValueSummary): string {
  // The model stores estimates, not realized value; periods remain explicit and one-offs remain one-off.
  if (value.type === 'qualitative') return 'Qualitative'
  if (value.type === 'unregistered') return 'No saved benefits'
  return value.frequency === 'RECURRING' && value.recurrence_period === 'YEARLY'
    ? 'Expected annual value'
    : 'Quantitative estimate'
}
