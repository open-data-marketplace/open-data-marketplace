import type { DomainStewardPersonResponse } from './domain_steward_person_response'
import type { DomainStewardAssignmentResponse } from './domain_steward_assignment_response'
import type { DomainStewardsPermissions } from './domain_stewards_permissions'

export interface DomainStewardsResponse {
  domain_owner: DomainStewardPersonResponse
  assignments: DomainStewardAssignmentResponse[]
  permissions: DomainStewardsPermissions
}
