import type { IdentityValidationProgress } from './identity_validation_progress'
import type { ReadinessVerificationProgress } from './readiness_verification_progress'

export interface CatalogDiscoveryProgress {
  catalogs_pinned: boolean
  total: number
  queued: number
  running: number
  complete: number
  partial_catalogs?: number
  failed: number
  revoked: number
  attempts: number
  unique_observations: number
  observation_versions: number
  replayed_observations: number
  requests: number
  phase: string
  validation?: IdentityValidationProgress | null
  readiness?: Record<string, ReadinessVerificationProgress>
}
