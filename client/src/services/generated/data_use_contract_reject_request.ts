export interface DataUseContractRejectRequest {
  expected_revision_id?: number | null
  approved_scope_hash?: string | null
  idempotency_key?: string | null
  approval_comment: string
}
