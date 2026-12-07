import { describe, expect, it } from 'vitest'
import {
  DATA_PRODUCT_ICONS,
  DEFAULT_DATA_PRODUCT_ICON,
  getDataProductIcon,
  isValidDataProductIcon,
} from './dataProductIcons'

describe('Data Product icon registry', () => {
  it('exposes 32 curated stable keys and falls back for unknown keys', () => {
    expect(DATA_PRODUCT_ICONS).toHaveLength(32)
    expect(DEFAULT_DATA_PRODUCT_ICON).toBe('database')
    expect(isValidDataProductIcon('cloud')).toBe(true)
    expect(isValidDataProductIcon('unknown-icon')).toBe(false)
    expect(getDataProductIcon('unknown-icon')).toBe(getDataProductIcon(DEFAULT_DATA_PRODUCT_ICON))
  })
})
