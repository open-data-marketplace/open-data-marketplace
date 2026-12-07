import { Braces, CircleHelp, Database, DatabaseZap, FileChartColumn, Table2 } from '@lucide/vue'
import { describe, expect, it } from 'vitest'
import { assetTypeIcon, normalizeAssetType } from './assetTypeIcons'

describe('asset type icon mapping', () => {
  it('normalizes the type names returned by Marketplace and technical sources', () => {
    expect(normalizeAssetType('APIs')).toBe('api')
    expect(normalizeAssetType('data-set')).toBe('dataset')
    expect(normalizeAssetType('Data Models')).toBe('data_model')
    expect(normalizeAssetType('dashboards')).toBe('dashboard')
  })

  it('uses the mapped icon for aliases and a generic icon for unknown types', () => {
    expect(assetTypeIcon('data_set')).toBe(DatabaseZap)
    expect(assetTypeIcon('APIs')).toBe(Braces)
    expect(assetTypeIcon('table')).toBe(Table2)
    expect(assetTypeIcon('Schemas')).toBe(Database)
    expect(assetTypeIcon('Database')).toBe(Database)
    expect(assetTypeIcon('Reports')).toBe(FileChartColumn)
    expect(assetTypeIcon('future_asset')).toBe(CircleHelp)
  })
})
