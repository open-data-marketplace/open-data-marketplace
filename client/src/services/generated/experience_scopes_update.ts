import type { DomainFeatureScopeChange } from './domain_feature_scope_change'
import type { ApplicationFeatureScopeRead } from './application_feature_scope_read'

export interface ExperienceScopesUpdate {
  changes?: DomainFeatureScopeChange[]
  application?: ApplicationFeatureScopeRead | null
}
