import type { FeatureScopeValues } from './feature_scope_values'

export interface PublicConfiguration {
  access_mode: "public" | "private"
  authentication_enabled: boolean
  registration_enabled: boolean
  experiences?: FeatureScopeValues
}
