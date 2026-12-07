import type { FeatureScopeValues } from './feature_scope_values'

export interface ApplicationFeatureScopeRead {
  settings: FeatureScopeValues
  version: string
}
