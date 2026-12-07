import { describe, expect, it } from 'vitest'
import { qualityMeasurement, qualityStructuredValue, qualityThreshold } from './qualityPresentation'
import { scoreDetails } from './scorePopoverFixtures'

describe('Provider-supplied quality measurements', () => {
  it('only adds units supplied in metadata and preserves zero and missing values', () => {
    const result = scoreDetails().checks[0].result
    expect(result).not.toBeNull()
    if (!result) throw new Error('Measurement fixture missing')
    expect(qualityMeasurement(result)).toBe('91.2%')
    expect(qualityMeasurement({ ...result, measured_value: '0', measured_value_json: null })).toBe(
      '0',
    )
    expect(
      qualityMeasurement({
        ...result,
        measured_value: '12450',
        measured_value_json: { unit: 'rows' },
      }),
    ).toBe('12,450 rows')
    expect(qualityMeasurement(null)).toBe('—')
  })
  it('summarizes explicit thresholds without interpreting a check name or inventing units', () => {
    expect(qualityThreshold({ unit: 'percent', pass_at_least: 95 })).toBe('Minimum 95%')
    expect(qualityThreshold({ minimum: 95 })).toBe('Minimum 95')
    expect(qualityThreshold({ unit: 'rows', maximum: 10 })).toBe('Maximum 10 rows')
    expect(qualityThreshold({ unusual: true })).toBe('Threshold: {"unusual":true}')
    expect(qualityStructuredValue({ unexpected: '<script>text</script>' })).toContain(
      '<script>text</script>',
    )
    expect(qualityStructuredValue({ long: 'x'.repeat(200) }).length).toBe(101)
  })
})
