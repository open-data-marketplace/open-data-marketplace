// OpenAPI schema: ReviewedRequestScope-Output
import type { AccessPolicyDocumentOutput } from './access_policy_document_output'

export interface ReviewedRequestScopeOutput {
  fingerprint: string
  policies: AccessPolicyDocumentOutput
}
