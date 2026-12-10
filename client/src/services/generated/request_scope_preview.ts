import type { JsonValue } from './json_value'
import type { TableBinding } from './table_binding'
import type { BundleBinding } from './bundle_binding'
import type { AccessPolicyDocumentOutput } from './access_policy_document_output'
import type { MaskingPolicyOption } from './masking_policy_option'

export interface RequestScopePreview {
  fingerprint: string
  odcs_document: Record<string, JsonValue>
  bindings: TableBinding[]
  bundles?: BundleBinding[]
  policies: AccessPolicyDocumentOutput
  masking_catalog: MaskingPolicyOption[]
  product_classifications?: Record<string, "UNCLASSIFIED" | "PUBLIC" | "INTERNAL" | "CONFIDENTIAL" | "HIGHLY_CONFIDENTIAL">
}
