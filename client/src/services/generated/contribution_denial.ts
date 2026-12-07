import type { ContributionAction } from './contribution_action'
import type { ContributionGroup } from './contribution_group'

export interface ContributionDenial {
  code: "PERMISSION_REQUIRED" | "DOMAIN_CONTRIBUTION_DISABLED" | "DOMAIN_SCOPE_UNAVAILABLE"
  message: string
  action: ContributionAction
  group?: ContributionGroup | null
  domain_id?: number | null
}
