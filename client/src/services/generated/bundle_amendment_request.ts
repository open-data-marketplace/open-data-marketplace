import type { BundleDecision } from './bundle_decision'

export interface BundleAmendmentRequest {
  expected_revision_id: number
  idempotency_key: string
  bundles: BundleDecision[]
  reason: string
}
