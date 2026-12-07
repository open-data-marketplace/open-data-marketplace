import type { AccessPolicyDocumentInput } from './access_policy_document_input'

export interface ReviewedRequestScope {
  fingerprint: string
  policies: AccessPolicyDocumentInput
}
