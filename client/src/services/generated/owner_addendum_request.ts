import type { AccessPolicyDocumentInput } from './access_policy_document_input'

export interface OwnerAddendumRequest {
  expected_revision_id: number
  idempotency_key: string
  policies: AccessPolicyDocumentInput
  reason: string
}
