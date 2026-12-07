import type { DataQualityResultRead } from '../../services/dataQuality'

export function qualityScore(value: string | null | undefined): string {
  return value == null
    ? 'Not assessed'
    : `${new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 }).format(Number(value))}%`
}

export function qualityDate(value: string | null | undefined, timeZone?: string): string {
  if (!value) return 'Never'
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
    timeZone,
  }).format(new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(value) ? value : `${value}Z`))
}

export function qualityStatus(status: string | null | undefined): string {
  return (
    (
      {
        green: 'Healthy',
        amber: 'Needs attention',
        red: 'Critical',
        unknown: 'Not assessed',
        pass: 'Pass',
        warn: 'Warn',
        fail: 'Fail',
        error: 'Error',
      } as Record<string, string>
    )[status ?? ''] ?? 'Not evaluated'
  )
}

export function qualityTone(
  status: string | null | undefined,
): 'success' | 'warning' | 'danger' | 'neutral' {
  if (status === 'green' || status === 'pass') return 'success'
  if (status === 'amber' || status === 'warn') return 'warning'
  if (status === 'red' || status === 'fail') return 'danger'
  return 'neutral'
}

export function qualityMeasurement(result: DataQualityResultRead | null | undefined): string {
  if (!result) return '—'
  // Only provider-supplied units may qualify a numeric measurement.
  if (result.measured_value == null)
    return result.measured_value_json == null ? '—' : 'Structured value'
  const value = new Intl.NumberFormat(undefined, { maximumFractionDigits: 6 }).format(
    Number(result.measured_value),
  )
  const metadata = result.measured_value_json
  const unit =
    result.measured_unit ??
    (metadata !== null && typeof metadata === 'object' && !Array.isArray(metadata)
      ? metadata.unit
      : null)
  if (unit === 'percent') return `${value}%`
  return typeof unit === 'string' ? `${value} ${unit}` : value
}

export function qualityStructuredValue(value: unknown): string {
  // Keep the preview concise; the Asset detail tab retains the full structured result.
  const text = JSON.stringify(value)
  return text && text.length > 100 ? `${text.slice(0, 100)}…` : (text ?? '—')
}

export function qualityThreshold(value: DataQualityResultRead['threshold_json']): string {
  if (value !== null && typeof value === 'object' && !Array.isArray(value)) {
    const format = (number: unknown) => {
      if (typeof number !== 'number' && typeof number !== 'string') return null
      return `${number}${value.unit === 'percent' ? '%' : typeof value.unit === 'string' ? ` ${value.unit}` : ''}`
    }
    // These are explicit provider metadata keys, not units inferred from check names.
    const minimum = format(value.pass_at_least ?? value.minimum)
    const maximum = format(value.pass_at_most ?? value.maximum)
    if (minimum !== null) return `Minimum ${minimum}`
    if (maximum !== null) return `Maximum ${maximum}`
  }
  return `Threshold: ${qualityStructuredValue(value)}`
}
