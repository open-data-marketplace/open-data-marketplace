import type { ClassificationPropagationSummary } from './generated/classification_propagation_summary'
import { request } from './auth'
import type { TargetReference } from './generated/target_reference'
import type { ClassificationTargetSummary } from './generated/classification_target_summary'
import type { EffectiveClassification } from './generated/effective_classification'
import type { ClassificationResponse } from './generated/classification_response'
import type { ClassificationAssignmentPage } from './generated/classification_assignment_page'
import type { AssignmentResponse } from './generated/assignment_response'
import type { AssignmentCreate } from './generated/assignment_create'
import type { AssignmentPatch } from './generated/assignment_patch'
import type { ImpactRequest } from './generated/impact_request'
import type { BatchRequest } from './generated/batch_request'
import type { ImpactResponse } from './generated/impact_response'

export type {
  TargetReference,
  ClassificationPropagationSummary,
  EffectiveClassification,
  ClassificationResponse,
  AssignmentResponse,
  ImpactResponse,
}
export const classificationLabels: Record<string, string> = {
  PUBLIC: 'Public',
  INTERNAL: 'Internal',
  CONFIDENTIAL: 'Confidential',
  HIGHLY_CONFIDENTIAL: 'Highly Confidential',
  UNCLASSIFIED: 'Unclassified',
}
export const classificationEntityLabels: Record<TargetReference['target_type'], string> = {
  DATA_ASSET: 'Data asset',
  CRITICAL_DATA_ELEMENT: 'CDE',
  DATA_PRODUCT: 'Data product',
  TAG: 'Tag',
}
export function classificationKey(target: TargetReference): string {
  // Polymorphic identity prevents overlapping numeric IDs from sharing a rendered badge.
  return `${target.target_type}:${target.target_id}`
}
export function classificationHref(target: TargetReference): string {
  // All sources use existing stable detail routes, including future non-Asset consumers.
  const routes = {
    DATA_ASSET: 'assets',
    CRITICAL_DATA_ELEMENT: 'critical-data-elements',
    DATA_PRODUCT: 'products',
    TAG: 'tags',
  }
  return `#${routes[target.target_type]}/${target.target_id}`
}
export function classificationSourceLabel(target: ClassificationTargetSummary): string {
  // Names and hierarchy types come from authorized backend projections, never inferred paths.
  const kind = target.asset_type
    ? target.asset_type[0].toUpperCase() + target.asset_type.slice(1)
    : classificationEntityLabels[target.target_type]
  return `${kind}: ${target.target_name || `#${target.target_id}`}`
}
export const getClassifications = (signal?: AbortSignal) =>
  // Fixed definitions are shared application reference data, not user-authored options.
  request<ClassificationResponse[]>('/classifications', 'GET', undefined, undefined, signal)
export const getEffectiveClassification = (target: TargetReference, signal?: AbortSignal) =>
  // Retrieve the authoritative level and readable source paths for an individual target.
  request<EffectiveClassification>(
    `/classifications/effective/${target.target_type}/${target.target_id}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
export async function getEffectiveClassifications(
  targets: TargetReference[],
  signal?: AbortSignal,
) {
  // Deduplicate and bound overview requests; the backend owns every effective-level calculation.
  const unique = [...new Map(targets.map((target) => [classificationKey(target), target])).values()]
  const result: EffectiveClassification[] = []
  for (let offset = 0; offset < unique.length; offset += 100) {
    result.push(
      ...(await request<EffectiveClassification[]>(
        '/classifications/effective/batch',
        'POST',
        { targets: unique.slice(offset, offset + 100) } satisfies BatchRequest,
        undefined,
        signal,
      )),
    )
  }
  return result
}
export const getDirectClassification = async (
  target: TargetReference,
  signal?: AbortSignal,
): Promise<AssignmentResponse | null> => {
  // Fetch the reviewed row version; effective responses intentionally contain no write token.
  const params = new URLSearchParams({
    target_type: target.target_type,
    target_id: String(target.target_id),
    limit: '1',
  })
  const page = await request<ClassificationAssignmentPage>(
    `/classification-assignments?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
  return page.items[0] ?? null
}
export const createClassification = (data: AssignmentCreate) =>
  // Only the checked administrator endpoint can create a direct confidentiality decision.
  request<AssignmentResponse>('/classification-assignments', 'POST', data)
export const updateClassification = (row: AssignmentResponse, data: AssignmentPatch) =>
  // Use Marketplace's optimistic concurrency contract, including delete operations.
  request<AssignmentResponse>(`/classification-assignments/${row.id}`, 'PATCH', data, {
    'If-Match': `"${row.row_version}"`,
  })
export const removeClassification = (row: AssignmentResponse) =>
  // Removal deletes the reviewed assignment while preserving its entity and inherited decisions.
  request<void>(`/classification-assignments/${row.id}`, 'DELETE', undefined, {
    'If-Match': `"${row.row_version}"`,
  })
export const previewClassification = (data: ImpactRequest, signal?: AbortSignal) =>
  // This read-only proposal never changes direct assignments or effective values.
  request<ImpactResponse>('/classifications/impact-preview', 'POST', data, undefined, signal)

export const getPropagationSummary = (target: TargetReference, signal?: AbortSignal) =>
  // Current propagation totals come from the bounded backend graph, never filtered result-page counts.
  request<ClassificationPropagationSummary>(
    `/classifications/propagation/${target.target_type}/${target.target_id}`,
    'GET',
    undefined,
    undefined,
    signal,
  )

export const getClassificationStatistics = (signal?: AbortSignal) =>
  // Overview counts are authoritative visible effective totals, never sums of client-loaded pages.
  request<import('./generated/classification_statistic').ClassificationStatistic[]>(
    '/classifications/statistics',
    'GET',
    undefined,
    undefined,
    signal,
  )
export const searchClassifiedEntities = (
  code: string,
  params: URLSearchParams,
  signal?: AbortSignal,
) =>
  // Classification mode shares Search rendering but keeps its fixed-level scope permanently in the API path.
  request<import('./generated/classification_discovery_page').ClassificationDiscoveryPage>(
    `/classifications/${encodeURIComponent(code)}/entities?${params}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
export function classificationPageHref(code: string): string | undefined {
  // Unclassified is calculated absence and deliberately has no fifth definition page.
  return code !== 'UNCLASSIFIED' && classificationLabels[code]
    ? `#classifications/${code.toLowerCase().replace(/_/g, '-')}`
    : undefined
}
