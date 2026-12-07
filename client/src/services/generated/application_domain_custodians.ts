import type { ApplicationDomainPerson } from './application_domain_person'
import type { ApplicationDomainCustodianAssignment } from './application_domain_custodian_assignment'
import type { ApplicationDomainCustodianPermissions } from './application_domain_custodian_permissions'

export interface ApplicationDomainCustodians {
  application_domain_owner: ApplicationDomainPerson
  assignments: ApplicationDomainCustodianAssignment[]
  permissions: ApplicationDomainCustodianPermissions
}
