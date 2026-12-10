// OpenAPI schema: ReviewedRequestScope-Input
import type { AccessPolicyDocumentInput } from './access_policy_document_input'

export interface ReviewedRequestScopeInput {
  fingerprint: string
  policies: AccessPolicyDocumentInput
}
