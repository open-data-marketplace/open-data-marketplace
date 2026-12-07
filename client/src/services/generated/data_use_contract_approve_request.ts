import type { AccessPolicyDocumentInput } from './access_policy_document_input'

export interface DataUseContractApproveRequest {
  expected_revision_id?: number | null
  approved_scope_hash?: string | null
  idempotency_key?: string | null
  policies?: AccessPolicyDocumentInput | null
  addendum_reason?: string | null
  approval_comment?: string | null
}
