import type { CommittedAddendumChange } from './committed_addendum_change'
import type { Author } from './author'
import type { ProductChanges } from './product_changes'
import type { JsonValue } from './json_value'
import type { AccessPolicyDocumentOutput } from './access_policy_document_output'
import type { BundleBinding } from './bundle_binding'
import type { BundleDecision } from './bundle_decision'
import type { TableBinding } from './table_binding'

export interface RevisionResponse {
  committed_changes?: CommittedAddendumChange[]
  id: number
  revision_number: number
  parent_revision_id: number | null
  revision_type: "requested" | "addendum" | "approval" | "amendment" | "rejection"
  revision_status: "draft" | "committed" | "approved" | "superseded"
  author: Author
  created_at: string
  submitted_at: string | null
  approved_at: string | null
  validation_status: "valid" | "not_validated"
  is_current: boolean
  is_effective: boolean
  change_summary: string
  content_hash: string
  odcs_api_version: string
  product_changes: ProductChanges[]
  comparison_complete: boolean
  odcs_yaml?: string | null
  odcs_document?: Record<string, JsonValue> | null
  policies?: AccessPolicyDocumentOutput | null
  bundles?: BundleBinding[]
  requester_bundle_decisions?: BundleDecision[]
  bindings?: TableBinding[] | null
}
