import type { AccessPolicyDocumentInput } from './access_policy_document_input'

export interface PolicyValidationRequest {
  expected_revision_id: number | null
  policies: AccessPolicyDocumentInput
}
