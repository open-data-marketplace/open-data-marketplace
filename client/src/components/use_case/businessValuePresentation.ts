import type { BusinessValueCreate } from '../../services/businessValues'

export const valueTypeLabels = { QUANTITATIVE: 'Quantitative', QUALITATIVE: 'Qualitative' }
export const categoryLabels: Record<BusinessValueCreate['category'], string> = {
  COST_REDUCTION: 'Cost reduction',
  REVENUE_GROWTH: 'Revenue growth',
  PRODUCTIVITY: 'Productivity',
  CUSTOMER_EXPERIENCE: 'Customer experience',
  RISK_REDUCTION: 'Risk reduction',
  QUALITY: 'Quality',
  STRATEGIC_ALIGNMENT: 'Strategic alignment',
  INNOVATION: 'Innovation',
  SUSTAINABILITY: 'Sustainability',
  OTHER: 'Other',
}
export const impactLabels = { LOW: 'Low', MEDIUM: 'Medium', HIGH: 'High' }
export const impactTones = { LOW: 'neutral', MEDIUM: 'warning', HIGH: 'success' } as const
export const periodLabels = { MONTHLY: 'Monthly', QUARTERLY: 'Quarterly', YEARLY: 'Yearly' }
const periodSuffixes = { MONTHLY: 'month', QUARTERLY: 'quarter', YEARLY: 'year' }

export function formatBenefitEstimate(
  value: Pick<
    BusinessValueCreate,
    'value_type' | 'estimated_value' | 'unit' | 'frequency' | 'recurrence_period'
  >,
  withFrequency = true,
): string {
  // Integer cents avoid floating-point rounding, even for the largest supported decimal.
  if (value.value_type === 'QUALITATIVE' || value.estimated_value == null) return 'Qualitative'
  const [whole = '0', fraction = ''] = String(value.estimated_value).split('.')
  const cents = BigInt(whole) * 100n + BigInt(fraction.padEnd(2, '0').slice(0, 2))
  let amount: string
  if (cents >= 100000000n && cents % 1000000n === 0n) {
    // Preserve exact hundredths of a million rather than silently rounding a stored estimate.
    const decimals = String((cents % 100000000n) / 1000000n)
      .padStart(2, '0')
      .replace(/0+$/, '')
    amount = `${cents / 100000000n}${decimals ? `.${decimals}` : ''}M`
  } else if (cents >= 100000n && cents % 100000n === 0n) amount = `${cents / 100000n}K`
  else
    amount =
      new Intl.NumberFormat('en-GB').format(BigInt(whole)) +
      (fraction && Number(fraction) !== 0 ? `.${fraction}` : '')
  const symbols: Record<string, string> = { EUR: '€', USD: '$', GBP: '£' }
  const unit = value.unit ?? ''
  const measurement = symbols[unit]
    ? `${symbols[unit]}${amount}`
    : `${amount}${unit === '%' ? '' : ' '}${unit}`
  if (!withFrequency) return measurement
  return value.frequency === 'ONE_OFF'
    ? `${measurement} (one-off)`
    : `${measurement}/${periodSuffixes[value.recurrence_period ?? 'YEARLY']}`
}

export function formatBenefitFrequency(value: BusinessValueCreate): string {
  // Qualitative recurring delivery is ongoing, with its declared period still visible.
  if (value.frequency === 'ONE_OFF') return 'One-off'
  const period = periodLabels[value.recurrence_period ?? 'YEARLY']
  return value.value_type === 'QUALITATIVE' ? `Ongoing · ${period.toLowerCase()}` : period
}
