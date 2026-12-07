import { describe, expect, it } from 'vitest'
import { formatAttributeDefault, parseAttributeDefault } from './attributeDefaults'
import type { AttributeDataType } from './assetAttributeTypes'
import type { JsonValue } from './generated/json_value'

describe('attribute defaults', () => {
  it.each<[AttributeDataType, string, JsonValue]>([
    ['string', '', ''],
    ['text', 'A comment\nwith lines', 'A comment\nwith lines'],
    ['integer', '0', 0],
    ['integer', '-42', -42],
    ['decimal', '12345678901234567890.1234567890', '12345678901234567890.1234567890'],
    ['boolean', 'false', false],
    ['boolean', 'true', true],
    ['date', '2028-02-29', '2028-02-29'],
    ['datetime', '2026-01-31T14:30:00+02:00', '2026-01-31T14:30:00+02:00'],
    ['json', '{"nullable":false,"values":[0,"x"]}', { nullable: false, values: [0, 'x'] }],
  ])('parses %s without inventing or losing values', (type, input, expected) => {
    expect(parseAttributeDefault(input, type, false)).toEqual(expected)
  })

  it.each<[AttributeDataType, string]>([
    ['integer', '1.2'],
    ['integer', ''],
    ['integer', '9007199254740993'],
    ['decimal', 'NaN'],
    ['decimal', ''],
    ['boolean', ''],
    ['boolean', '0'],
    ['date', '2026-02-30'],
    ['date', '2026-13-01'],
    ['datetime', '2026-02-30T12:00:00'],
    ['datetime', 'not a date'],
    ['json', '{'],
    ['json', '{"number":1e400}'],
    ['json', '{"number":9007199254740993}'],
  ])('rejects invalid %s defaults: %s', (type, input) => {
    expect(() => parseAttributeDefault(input, type, false)).toThrow()
  })

  it('validates arrays against the definition type and preserves decimal strings', () => {
    expect(parseAttributeDefault('["1.2345678901","2.3"]', 'decimal', true)).toEqual([
      '1.2345678901',
      '2.3',
    ])
    expect(parseAttributeDefault('[false,true]', 'boolean', true)).toEqual([false, true])
    expect(() => parseAttributeDefault('[1,"two"]', 'integer', true)).toThrow()
    expect(() => parseAttributeDefault('false', 'boolean', true)).toThrow('JSON array')
    expect(() => parseAttributeDefault('[null]', 'string', true)).toThrow()
  })

  it('formats existing false, zero, strings, JSON and multi-value defaults for editing', () => {
    expect(formatAttributeDefault(null, 'date', false)).toBe('')
    expect(formatAttributeDefault(false, 'boolean', false)).toBe('false')
    expect(formatAttributeDefault(0, 'integer', false)).toBe('0')
    expect(formatAttributeDefault('1.20', 'decimal', false)).toBe('1.20')
    expect(JSON.parse(formatAttributeDefault(['a', 'b'], 'string', true))).toEqual(['a', 'b'])
    expect(JSON.parse(formatAttributeDefault({ active: false }, 'json', false))).toEqual({
      active: false,
    })
  })
})
