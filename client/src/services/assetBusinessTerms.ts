import { getAsset } from './assets'
import { request } from './auth'
import { getEffectiveCapabilitiesForResources } from './authorization'
import type { AssetBusinessTermLink } from './generated/asset_business_term_link'
import type { AssetBusinessTermSummary } from './generated/asset_business_term_summary'
import type { BusinessTermSearchResult } from './generated/business_term_search_result'
import type { Glossary } from './glossaries'
import { getSourceSystem } from './sourceSystems'

// Follow the mapping service's effective Data Domain rules for inherited and overridden Assets.
export async function getAssetBusinessTermDomain(assetId: number) {
  const asset = await getAsset(assetId)
  if (asset.source_system_id == null || asset.status === 'archived') return null
  if (asset.data_domain_id != null) return asset.data_domain_id
  if (asset.assignment_mode === 'inherited' && asset.assignment_resolved_at == null) {
    const source = await getSourceSystem(asset.source_system_id, false)
    return source.data_domain_id ?? null
  }
  return asset.effective_data_domain_id ?? null
}

// Glossary browsing exposes a domain filter, with name filtering handled by the picker.
export async function listAssetBusinessTermGlossaries(domainId: number, signal?: AbortSignal) {
  const glossaries: Glossary[] = []
  const limit = 100
  for (let offset = 0; ; offset += limit) {
    const page = await request<Glossary[]>(
      `/glossaries?scope=terms&domain_id=${domainId}&offset=${offset}&limit=${limit}`,
      'GET',
      undefined,
      undefined,
      signal,
    )
    glossaries.push(...page)
    if (page.length < limit) return glossaries
  }
}

// Show only active Terms the user can manage, using the same authority as the mapping endpoint.
export async function searchAssetBusinessTerms(
  glossaryId: number,
  query: string,
  signal?: AbortSignal,
) {
  const params = new URLSearchParams({
    glossary_id: String(glossaryId),
    q: query.trim().slice(0, 255),
    archived: 'false',
    compact: 'true',
    limit: '25',
  })
  const terms = await request<BusinessTermSearchResult[]>(
    `/business-terms?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
  const capabilities = await getEffectiveCapabilitiesForResources(
    'business_term',
    terms.map((term) => term.id),
  )
  const manageableIds = new Set(
    capabilities.items
      .filter(({ capabilities }) => capabilities.edit)
      .map((item) => item.resource_id),
  )
  return terms.filter((term) => manageableIds.has(term.id))
}

// Save an explicit Business Term–Asset mapping independently from Asset metadata.
export const linkAssetBusinessTerm = (assetId: number, termId: number) =>
  request<unknown>(`/business-terms/${termId}/asset-mappings`, 'POST', { asset_id: assetId })

// Read the saved links from the Asset so links created elsewhere can also be removed.
export const listAssetBusinessTermLinks = (assetId: number) =>
  request<AssetBusinessTermLink[]>(`/data-assets/${assetId}/business-term-links`, 'GET')

// Remove only the selected relationship using the canonical Term-side endpoint.
export const unlinkAssetBusinessTerm = (assetId: number, termId: number) =>
  request<void>(`/business-terms/${termId}/asset-mappings/${assetId}`, 'DELETE')

// Overview readers get only the linked Terms they can open.
export const listAssetBusinessTermSummaries = (assetId: number, signal?: AbortSignal) =>
  request<AssetBusinessTermSummary[]>(
    `/assets/${assetId}/business-terms`,
    'GET',
    undefined,
    undefined,
    signal,
  )
