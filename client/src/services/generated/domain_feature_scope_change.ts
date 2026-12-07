import type { FeatureScopeValues } from './feature_scope_values'

export interface DomainFeatureScopeChange {
  domain_id: number
  version: string
  settings: FeatureScopeValues
}
