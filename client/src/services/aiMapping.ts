import { request } from './auth'
import type { AssetPage } from './generated/asset_page'
import { listAssetTypes } from './assets'
import { assetTypeIcon } from '../components/shared/assetTypeIcons'
import type { AppSelectOption } from '../components/shared/AppSelect.vue'
import type { AnalysisRead } from './generated/analysis_read'
import type { SuggestionRead } from './generated/suggestion_read'
import type { MappingRequest } from './generated/mapping_request'
import type { CollectionAnalysisRead } from './collectionMapping'
import type { PhysicalAnalysisRead } from './physicalMapping'
export type { AnalysisRead, SuggestionRead }

const root = (glossaryId: number) => `/glossaries/${glossaryId}/ai-mapping-analyses`

export function startMapping(glossaryId: number, data: MappingRequest): Promise<AnalysisRead> {
  // Only an explicit Analyze action queues a paid generation run.
  return request(root(glossaryId), 'POST', data)
}
export function getMapping(
  glossaryId: number,
  analysisId: number,
  signal?: AbortSignal,
): Promise<AnalysisRead> {
  // Refresh and polling read persisted decisions without regenerating suggestions.
  return request(`${root(glossaryId)}/${analysisId}`, 'GET', undefined, undefined, signal)
}
export function clearMapping(glossaryId: number, analysisId: number): Promise<void> {
  // Remove this saved review only; accepted canonical links belong to their normal catalogue lifecycle.
  return request(`${root(glossaryId)}/${analysisId}`, 'DELETE')
}
export function decideMapping(
  glossaryId: number,
  analysisId: number,
  suggestionId: number,
  decision: 'accept' | 'decline',
): Promise<SuggestionRead> {
  // Approval uses the checked canonical endpoint rather than separately creating a link.
  return request(
    `${root(glossaryId)}/${analysisId}/suggestions/${suggestionId}/${decision}`,
    'POST',
  )
}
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
export async function searchMappingAssets(
  glossaryId: number,
  query: string,
  signal?: AbortSignal,
): Promise<AppSelectOption<number | null>[]> {
  return searchMappingAssetOptions(`${root(glossaryId)}/available-assets`, query, signal)
}
export async function searchMappingAssetOptions(
  endpoint: string,
  query: string,
  signal?: AbortSignal,
): Promise<AppSelectOption<number | null>[]> {
  // Resolve supported metamodel IDs, then search one bounded server-filtered catalogue page.
  const types = (await listAssetTypes()).items.filter((type) =>
    ['database', 'table'].includes(type.code),
  )
  if (!types.length) return []
  const byId = new Map(types.map((type) => [type.id, type]))
  // Each mapper's server endpoint enforces its own governance and scope rules.
  const params = new URLSearchParams({ search: query, limit: '20' })
  const page = await request<AssetPage>(
    `${endpoint}?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
  return page.items.map((asset) => {
    const type = byId.get(asset.asset_type_id)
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
