import type { FeatureScopeValues } from './feature_scope_values'

export interface DomainFeatureScopeRead {
  domain_id: number
  name: string
  parent_domain_id: number | null
  settings: FeatureScopeValues
  customized: boolean
  version: string
}
