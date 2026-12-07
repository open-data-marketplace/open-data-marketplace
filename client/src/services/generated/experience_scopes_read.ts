import type { ApplicationFeatureScopeRead } from './application_feature_scope_read'
import type { DomainFeatureScopeRead } from './domain_feature_scope_read'

export interface ExperienceScopesRead {
  application: ApplicationFeatureScopeRead
  domains: DomainFeatureScopeRead[]
}
