import type { PublicationActor } from './publication_actor'
import type { PublicationReleaseSummary } from './publication_release_summary'
import type { ProductMajorSummary } from './product_major_summary'
import type { NextMajorCandidate } from './next_major_candidate'
import type { PublicationPermissions } from './publication_permissions'

export interface ProductPublicationDetail {
  data_product_id: number
  family_id: number
  family_public_id: string
  major_version: number
  environment: string
  predecessor_id: number | null
  publication_method: "steward_ui" | "programmatic"
  creation_method_known: boolean
  creation_actor: PublicationActor | null
  current_release: PublicationReleaseSummary | null
  siblings: ProductMajorSummary[]
  next_major: NextMajorCandidate
  permissions: PublicationPermissions
}
