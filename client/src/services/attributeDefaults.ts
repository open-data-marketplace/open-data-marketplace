import type { JsonValue } from './generated/json_value'
import type { AttributeDataType } from './assetAttributeTypes'

function isJsonValue(value: unknown): value is JsonValue {
  if (value === null || typeof value === 'string' || typeof value === 'boolean') return true
  if (typeof value === 'number')
    return Number.isFinite(value) && (!Number.isInteger(value) || Number.isSafeInteger(value))
  if (Array.isArray(value)) return value.every(isJsonValue)
  return typeof value === 'object' && Object.values(value).every(isJsonValue)
}

function parseJson(text: string): JsonValue {
  let parsed: unknown
  try {
    parsed = JSON.parse(text)
  } catch {
    throw new Error('Default value must be valid JSON.')
  }
  if (!isJsonValue(parsed))
    throw new Error(
      "JSON numbers must be finite and integers must be within JavaScript's safe range. Use strings for larger identifiers or precise decimals.",
    )
  return parsed
}

function validDate(value: string) {
  return (
    /^\d{4}-\d{2}-\d{2}$/.test(value) &&
    !Number.isNaN(Date.parse(value)) &&
    new Date(value).toISOString().slice(0, 10) === value
  )
}

function validateScalar(value: JsonValue, type: AttributeDataType) {
  let valid = true
  switch (type) {
    case 'string':
    case 'text':
      valid = typeof value === 'string'
      break
    case 'integer':
      valid = typeof value === 'number' && Number.isSafeInteger(value)
      break
    case 'decimal':
      valid =
        (typeof value === 'string' &&
          /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(value)) ||
        (typeof value === 'number' && Number.isFinite(value))
      break
    case 'boolean':
      valid = typeof value === 'boolean'
      break
    case 'date':
      valid = typeof value === 'string' && validDate(value)
      break
    case 'datetime':
      valid =
        typeof value === 'string' &&
        validDate(value.slice(0, 10)) &&
        /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(value) &&
        !Number.isNaN(Date.parse(value))
      break
    case 'json':
      valid = value !== null
  }
  if (!valid) {
    if (type === 'integer')
      throw new Error(
        "Default value must be a whole number within JavaScript's safe integer range.",
      )
    throw new Error(
      `Default value must be valid for ${type}${type === 'datetime' ? ' (ISO 8601)' : ''}.`,
    )
  }
}

export function parseAttributeDefault(
  text: string,
  type: AttributeDataType,
  multiValue: boolean,
): JsonValue {
  if (multiValue) {
    const value = parseJson(text)
    if (!Array.isArray(value)) throw new Error('A multi-value default must be a JSON array.')
    value.forEach((item) => validateScalar(item, type))
    return value
  }
  let value: JsonValue = text
  if (type === 'json') return parseJson(text)
  if (type === 'boolean') {
    if (text !== 'true' && text !== 'false')
      throw new Error('Select true or false for the default value.')
    value = text === 'true'
  } else if (type === 'integer') {
    if (!/^[+-]?\d+$/.test(text.trim())) throw new Error('Default value must be a whole number.')
    value = Number(text)
  }
  validateScalar(value, type)
  return value
}

export function formatAttributeDefault(
  value: JsonValue,
  type: AttributeDataType,
  multiValue: boolean,
): string {
  if (value === null) return ''
  if (multiValue || type === 'json') return JSON.stringify(value, null, 2)
  return String(value)
}
