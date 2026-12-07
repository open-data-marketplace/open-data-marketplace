import type { EntityReference } from './entity_reference'

export interface ResponsibilitiesRequest {
  domain_ids?: number[] | null
  domain_scope?: "direct" | "descendants"
  include_enterprise_shared?: boolean | null
  include_unassigned?: boolean | null
  entities: EntityReference[]
}
