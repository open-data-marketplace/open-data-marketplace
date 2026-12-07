import { request } from './auth'
import type { ExplorerGraph } from './generated/explorer_graph'
export type { ExplorerGraph } from './generated/explorer_graph'
export type { ExplorerNode } from './generated/explorer_node'

export type LineageView = 'local' | 'cross_domain'
export function getBusinessExplorer(id: number, signal?: AbortSignal, view: LineageView = 'local') {
  // One authorized request supplies every card and its inspector context for this visit.
  return request<ExplorerGraph>(
    `/business-terms/${id}/explorer?view=${view}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export function getLogicalExplorer(
  modelId: number,
  kind: 'logical_entity' | 'logical_attribute',
  id: number,
  signal?: AbortSignal,
) {
  // Logical roots reuse the same server graph contract and checked membership traversal.
  const query = new URLSearchParams({
    [kind === 'logical_entity' ? 'entity_id' : 'attribute_id']: String(id),
  })
  return request<ExplorerGraph>(
    `/logical-data-models/${modelId}/explorer?${query}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export function getProductExplorer(id: number, signal?: AbortSignal) {
  // Product visits reuse the same graph and inspector contract as Business and Logical starting subjects.
  return request<ExplorerGraph>(
    `/data-products/${id}/explorer`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export function getUseCaseExplorer(id: number, signal?: AbortSignal) {
  // Registered Product evidence uses the same graph contract and checked traversal as other subjects.
  return request<ExplorerGraph>(`/use-cases/${id}/explorer`, 'GET', undefined, undefined, signal)
}

export function getAssetExplorer(id: number, signal?: AbortSignal) {
  // The exact Asset is the root of the same bounded graph used by other catalogue subjects.
  return request<ExplorerGraph>(`/assets/${id}/explorer`, 'GET', undefined, undefined, signal)
}
