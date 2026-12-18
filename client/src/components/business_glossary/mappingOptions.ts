import { assetTypeIcon } from '../shared/assetTypeIcons'
import type { AppSelectOption } from '../shared/AppSelect.vue'
import type { AnalysisRead } from '../../services/generated/analysis_read'
import type { CollectionAnalysisRead } from '../../services/collectionMapping'
import type { PhysicalAnalysisRead } from '../../services/physicalMapping'
import { searchMappingAssets } from '../../services/aiMapping'
import { searchMappingModels } from '../../services/collectionMapping'
import { searchPhysicalMappingAssets } from '../../services/physicalMapping'

export function metadataText(context: Record<string, unknown>, key: string): string {
  // Metadata remains plain text even when the provider's source includes markup or instructions.
  return typeof context[key] === 'string' ? context[key] : ''
}
export function assetPath(context: Record<string, unknown>): string {
  // Assets without qualified names still retain the explicit parent context supplied by the backend.
  const qualified = metadataText(context, 'qualified_name')
  if (qualified) return qualified
  const parents = context.parents
  return Array.isArray(parents)
    ? parents
        .flatMap((parent: unknown) => {
          if (
            !parent ||
            typeof parent !== 'object' ||
            !('name' in parent) ||
            typeof parent.name !== 'string'
          )
            return []
          return [parent.name]
        })
        .join(' / ')
    : ''
}
export function scopeOption(
  analysis: AnalysisRead | CollectionAnalysisRead | PhysicalAnalysisRead,
): AppSelectOption<number | null> {
  // Restore the original scope's identity independently of subsequent picker changes.
  const kind = metadataText(analysis.scope_context, 'type')
  if (!('asset_id' in analysis))
    return {
      value: analysis.logical_model_id,
      label: metadataText(analysis.scope_context, 'name') || `Model ${analysis.logical_model_id}`,
      description: metadataText(analysis.scope_context, 'code'),
      badge: 'Logical data model',
    }
  return {
    value: analysis.asset_id,
    label: metadataText(analysis.scope_context, 'name') || `Asset ${analysis.asset_id}`,
    description: metadataText(analysis.scope_context, 'qualified_name'),
    badge: kind === 'database' ? 'Database' : 'Table',
    icon: assetTypeIcon(kind),
  }
}

export async function searchScopeOptions(
  context: 'physical' | 'collection' | 'glossary',
  ownerId: number,
  query: string,
  signal?: AbortSignal,
): Promise<AppSelectOption<number | null>[]> {
  // Collections select a logical model. Both other workflows select physical assets.
  if (context === 'collection') {
    const models = await searchMappingModels(ownerId, query, signal)
    return models.map((row) => ({
      value: row.id,
      label: row.name,
      description: row.context ?? '',
      badge: 'Logical data model',
    }))
  }
  const search = context === 'physical' ? searchPhysicalMappingAssets : searchMappingAssets
  const rows = await search(ownerId, query, signal)
  return rows.map(({ asset, type }) => {
    return {
      value: asset.id,
      label: asset.display_name || asset.name,
      badge: type?.name,
      icon: assetTypeIcon(type?.code ?? ''),
      description: [
        asset.external_qualified_name,
        asset.source_system_id ? `Source system #${asset.source_system_id}` : `Asset #${asset.id}`,
      ]
        .filter(Boolean)
        .join(' · '),
    }
  })
}
