import type { DeclarationIssue } from './declaration_issue'
import type { CompatibilityReport } from './compatibility_report'
import type { ComparedRelease } from './compared_release'
import type { PublicationOwnerReference } from './publication_owner_reference'
import type { PublicationAssetReference } from './publication_asset_reference'
import type { JsonValue } from './json_value'
import type { ReleaseChange } from './release_change'
import type { PublicationMembershipChanges } from './publication_membership_changes'
import type { PublicationApprovalRequirements } from './publication_approval_requirements'

export interface PublicationValidation {
  valid?: true
  family_public_id: string
  version: string
  data_product_id: number | null
  family_id: number | null
  exposed_asset_ids: number[]
  schema_sha256: string
  profile_version?: string
  limitations: string[]
  evidence_issues?: DeclarationIssue[]
  advisory?: true
  comparison: CompatibilityReport
  existing_release_id?: number | null
  major_version: number
  environment: string
  predecessor_id: number | null
  predecessor_release: ComparedRelease | null
  expected_current_version: string | null
  expected_revision: string
  resolved_owner: PublicationOwnerReference
  resolved_outputs: PublicationAssetReference[]
  proposed_metadata: Record<string, JsonValue>
  proposed_schema_snapshot: Record<string, JsonValue>
  declaration_sha256: string
  schema_snapshot_sha256: string
  metadata_changes: ReleaseChange[]
  membership_changes: PublicationMembershipChanges
  approval_requirements: PublicationApprovalRequirements
  ready_to_publish: boolean
  warnings: DeclarationIssue[]
  applies_changes?: boolean
}
