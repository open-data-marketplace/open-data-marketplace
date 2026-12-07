import { anonymousVisitor } from './accessState'
import type { EffectiveCapabilities } from './generated/effective_capabilities'
import type { EffectiveCapabilitiesPage } from './generated/effective_capabilities_page'
import type { PermissionReference } from './generated/permission_reference'
import { request } from './auth'

export type AuthorizationResource = EffectiveCapabilities['resource_type']

export interface CapabilityContext {
  resourceId?: number
  domainId?: number
  glossaryId?: number
  dataProductId?: number
  sourceSystemId?: number
}

export function getEffectiveCapabilities(
  resourceType: AuthorizationResource,
  context: CapabilityContext = {},
): Promise<EffectiveCapabilities> {
  if (anonymousVisitor.value) return Promise.resolve({ resource_type: resourceType })
  const params = new URLSearchParams({ resource_type: resourceType })
  if (context.resourceId !== undefined) params.set('resource_id', String(context.resourceId))
  if (context.domainId !== undefined) params.set('domain_id', String(context.domainId))
  if (context.glossaryId !== undefined) params.set('glossary_id', String(context.glossaryId))
  if (context.dataProductId !== undefined)
    params.set('data_product_id', String(context.dataProductId))
  if (context.sourceSystemId !== undefined)
    params.set('source_system_id', String(context.sourceSystemId))
  return request<EffectiveCapabilities>(`/authorization/capabilities?${params}`, 'GET')
}

export async function getEffectiveCapabilitiesForResources(
  resourceType: AuthorizationResource,
  resourceIds: number[],
): Promise<EffectiveCapabilitiesPage> {
  if (anonymousVisitor.value)
    return {
      resource_type: resourceType,
      items: resourceIds.map((resource_id) => ({
        resource_id,
        capabilities: { resource_type: resourceType },
      })),
    }
  const batches: number[][] = []
  for (let index = 0; index < resourceIds.length; index += 100) {
    batches.push(resourceIds.slice(index, index + 100))
  }
  // Keep the number of in-flight policy requests bounded for large relationship lists.
  const items: EffectiveCapabilitiesPage['items'] = []
  for (const batch of batches) {
    const params = new URLSearchParams({ resource_type: resourceType })
    batch.forEach((id) => params.append('resource_ids', String(id)))
    const page = await request<EffectiveCapabilitiesPage>(
      `/authorization/capabilities/batch?${params}`,
      'GET',
    )
    items.push(...page.items)
  }
  return { resource_type: resourceType, items }
}

export async function getEffectiveCapabilitiesForDomains(
  resourceType: AuthorizationResource,
  domainIds: number[],
): Promise<EffectiveCapabilitiesPage> {
  if (anonymousVisitor.value)
    return {
      resource_type: resourceType,
      items: domainIds.map((resource_id) => ({
        resource_id,
        capabilities: { resource_type: resourceType },
      })),
    }
  // Editors resolve at most one hundred domain permissions per request, sequentially.
  const items: EffectiveCapabilitiesPage['items'] = []
  const uniqueIds = [...new Set(domainIds)]
  for (let index = 0; index < uniqueIds.length; index += 100) {
    const params = new URLSearchParams({ resource_type: resourceType })
    for (const id of uniqueIds.slice(index, index + 100)) params.append('domain_ids', String(id))
    const page = await request<EffectiveCapabilitiesPage>(
      `/authorization/capabilities/domains?${params}`,
      'GET',
    )
    items.push(...page.items)
  }
  return { resource_type: resourceType, items }
}

/** Load the administrator's read-only reference of supported roles and action grants. */
export function getPermissionReference(): Promise<PermissionReference> {
  return request<PermissionReference>('/authorization/permission-reference', 'GET')
}
